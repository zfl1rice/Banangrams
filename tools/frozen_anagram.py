"""Inference components from the frozen 12-block generator and refreshed R2 CNN."""


import argparse, hashlib, json, math
from dataclasses import dataclass
from pathlib import Path
import string
import os
os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG', ':4096:8')
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F


PAD = 26
LENGTHS = tuple(range(2,10))


def board_of(observation):
    board = observation["board"]
    return board if isinstance(board, dict) else {(r, c): letter for r, c, letter in board}


@dataclass(frozen=True)
class ModelConfig:
    dimension: int = 64
    heads: int = 4
    layers: int = 2
    relative_exact: int = 32
    relative_log_bins: int = 8
    max_word_length: int = 32
    length_conditioning: bool = False
    decoder_type: str = "gru"
    decoder_layers: int = 1
    decoder_heads: int = 4
    decoder_feedforward: int = 128
    decoder_dropout: float = 0.0

    def validate(self):
        if self.dimension < 8 or self.heads < 1 or self.dimension % self.heads or self.layers < 1 or self.max_word_length < 2:
            raise ValueError("invalid model dimensions or word length")
        if self.relative_exact < 1 or self.relative_log_bins < 1:
            raise ValueError("relative position ranges must be positive")
        if self.decoder_type not in ("gru", "transformer", "rack_transformer"):
            raise ValueError("unknown decoder architecture")
        if self.decoder_type in ("transformer", "rack_transformer") and (not self.length_conditioning or self.decoder_layers < 1 or
                self.decoder_heads < 1 or self.dimension % self.decoder_heads or self.decoder_feedforward < 1 or
                not 0 <= self.decoder_dropout < 1):
            raise ValueError("invalid Transformer decoder configuration")
        return self

def relative_bucket(delta, exact, logarithmic):
    magnitude = delta.abs()
    tail = exact + torch.floor(torch.log2((magnitude - exact).clamp(min=1).float())).long() + 1
    magnitude = torch.where(magnitude <= exact, magnitude, tail).clamp(max=exact + logarithmic)
    return magnitude * delta.sign() + exact + logarithmic

def collate_observations(observations, device):
    boards = [board_of(o) for o in observations]
    length = max(1, max(map(len, boards)))
    letters = torch.full((len(boards), length), 26, dtype=torch.long, device=device)
    positions = torch.zeros((len(boards), length, 2), dtype=torch.long, device=device)
    visible = torch.zeros((len(boards), length), dtype=torch.bool, device=device)
    contexts = []
    for i, (o, board) in enumerate(zip(observations, boards)):
        for j, (position, letter) in enumerate(sorted(board.items())):
            letters[i, j] = ord(letter) - 65
            positions[i, j] = torch.tensor(position, device=device)
            visible[i, j] = True
        if not board:
            visible[i, 0] = True  # One explicit empty-board token, never an actual selectable anchor.
        validation, facts = o.get("validation"), o.get("last_action")
        event = facts["event"] if facts else "none"
        contexts.append([o["rack"][chr(65 + c)] / 21 for c in range(26)] + [
            math.log1p(o["pool_size"]), math.log1p(o["elapsed_time"]), math.log1p(o["remaining_time"]),
            float(o["status"] == "finished"), float(validation is not None),
            float(validation["fresh"]) if validation else 0,
            float(validation["report"]["valid"]) if validation else 0,
            float(facts["success"]) if facts else 0,
            *[float(event == name) for name in ("solo_draw", "peel", "completed")],
            math.log1p(o.get("step_index", 0)), math.log1p(o.get("board_revision", 0)),
        ])
    return letters, positions, visible, torch.tensor(contexts, dtype=torch.float32, device=device)

class RelativeAttentionBlock(nn.Module):
    def __init__(self, config):
        super().__init__()
        self.config = config
        d = config.dimension
        self.qkv = nn.Linear(d, 3 * d)
        buckets = 2 * (config.relative_exact + config.relative_log_bins) + 1
        self.row_bias = nn.Embedding(buckets, config.heads)
        self.col_bias = nn.Embedding(buckets, config.heads)
        self.output = nn.Linear(d, d)
        self.norm1, self.norm2 = nn.LayerNorm(d), nn.LayerNorm(d)
        self.feedforward = nn.Sequential(nn.Linear(d, 2 * d), nn.GELU(), nn.Linear(2 * d, d))

    def forward(self, x, positions, visible):
        batch, length, dimension = x.shape
        heads = self.config.heads
        q, k, v = self.qkv(x).reshape(batch, length, 3, heads, dimension // heads).permute(2, 0, 3, 1, 4)
        delta = positions[:, :, None, :] - positions[:, None, :, :]
        buckets = relative_bucket(delta, self.config.relative_exact, self.config.relative_log_bins)
        bias = (self.row_bias(buckets[..., 0]) + self.col_bias(buckets[..., 1])).permute(0, 3, 1, 2)
        scores = (q @ k.transpose(-2, -1)) / math.sqrt(dimension // heads) + bias
        scores = scores.masked_fill(~visible[:, None, None, :], float("-inf"))
        attended = (scores.softmax(-1) @ v).transpose(1, 2).reshape(batch, length, dimension)
        x = self.norm1(x + self.output(attended))
        x = self.norm2(x + self.feedforward(x))
        return x * visible.unsqueeze(-1)

class StateEncoder(nn.Module):
    """Reusable board/rack encoder; a future critic can share it without actor heads."""
    def __init__(self, config):
        super().__init__()
        self.config = config
        d = config.dimension
        self.letter_embedding = nn.Embedding(28, d)
        buckets = 2 * (config.relative_exact + config.relative_log_bins) + 1
        self.row_embedding, self.col_embedding = nn.Embedding(buckets, d), nn.Embedding(buckets, d)
        self.blocks = nn.ModuleList(RelativeAttentionBlock(config) for _ in range(config.layers))
        self.rack_context = nn.Sequential(nn.Linear(39, d), nn.GELU(), nn.Linear(d, d))
        self.combine = nn.Sequential(nn.Linear(2 * d, d), nn.GELU(), nn.LayerNorm(d))

    def forward(self, observations):
        device = next(self.parameters()).device
        letters, positions, visible, context = collate_observations(observations, device)
        local = positions - positions[:, :1, :]
        buckets = relative_bucket(local, self.config.relative_exact, self.config.relative_log_bins)
        tokens = self.letter_embedding(letters) + self.row_embedding(buckets[..., 0]) + self.col_embedding(buckets[..., 1])
        for block in self.blocks:
            tokens = block(tokens, positions, visible)
        pooled = (tokens * visible.unsqueeze(-1)).sum(1) / visible.sum(1, keepdim=True)
        return tokens, self.combine(torch.cat((pooled, self.rack_context(context)), dim=-1))


class CausalWordDecoder(nn.Module):
    def __init__(self, config):
        super().__init__()
        d=config.dimension
        self.context_projection=nn.Linear(d,d)
        self.positions=nn.Embedding(9,d)  # BOS + at most eight previous letters.
        self.blocks=nn.ModuleList([nn.TransformerEncoderLayer(d,config.decoder_heads,
            dim_feedforward=config.decoder_feedforward,dropout=config.decoder_dropout,
            activation='gelu',batch_first=True,norm_first=True) for _ in range(config.decoder_layers)])
        self.norm=nn.LayerNorm(d)

    def forward(self, embeddings, condition, visible):
        if embeddings.shape[1]>9 or not bool(visible[:,0].all()):
            raise ValueError('decoder requires visible BOS and at most nine positions')
        positions=torch.arange(embeddings.shape[1],device=embeddings.device)
        x=embeddings+self.positions(positions)[None]+self.context_projection(condition)[:,None,:]
        causal=torch.ones((len(positions),len(positions)),dtype=torch.bool,device=x.device).triu(1)
        for block in self.blocks:
            x=block(x,src_mask=causal,src_key_padding_mask=~visible)
        return self.norm(x).masked_fill(~visible[:,:,None],0)


class Generator(nn.Module):
    def __init__(self, config=ModelConfig()):
        super().__init__()
        self.config = config.validate()
        if config.decoder_type != "transformer":
            raise ValueError("expected Transformer checkpoint")
        d = config.dimension
        self.encoder = StateEncoder(config)
        self.anchor_query = nn.Linear(d, d)
        self.condition = nn.Linear(2 * d, d)
        self.direction_head = nn.Linear(d, 2)
        self.direction_embedding = nn.Embedding(2, d)
        self.index_head = nn.Linear(d, config.max_word_length)
        self.index_embedding = nn.Embedding(config.max_word_length, d)
        self.decoder = CausalWordDecoder(config)
        self.letter_head = nn.Linear(d, 27)
        if config.length_conditioning:
            self.requested_length_embedding = nn.Embedding(8, d)
            nn.init.zeros_(self.requested_length_embedding.weight)

    def _single_word_conditions(self, tokens, context, observation, requested_length=None):
        if board_of(observation) or observation['pool_size']:
            raise ValueError('empty board and pool required')
        if type(requested_length) is not int or requested_length not in LENGTHS:
            raise ValueError('requested length must be 2 through 9')
        condition = torch.tanh(self.condition(torch.cat((context, tokens[0]))))
        condition = condition + self.direction_embedding.weight[0] + self.index_embedding.weight[0]
        condition = condition + self.requested_length_embedding.weight[requested_length - 2]
        return condition

    def prefix_logits(self, input_ids, conditions, visible, **decoder_inputs):
        """Inputs are BOS followed by already generated letters, never current targets."""
        return self.letter_head(self.decoder(self.encoder.letter_embedding(input_ids),conditions,visible,**decoder_inputs))


class Recognizer(nn.Module):
    def __init__(self,d):
        nn.Module.__init__(self)
        self.embedding=nn.Embedding(27,64,padding_idx=PAD)
        self.branches=nn.ModuleList(nn.Conv1d(64,d,k) for k in (2,3,5,7,9))
        self.head=nn.Sequential(nn.Linear(5*d,d),nn.GELU(),nn.Linear(d,1))

    def forward(self,ids,visible):
        x=(self.embedding(ids)*visible[...,None]).transpose(1,2);pooled=[]
        for branch in self.branches:
            k=branch.kernel_size[0];left=(k-1)//2;right=k-1-left
            features=F.gelu(branch(F.pad(x,(left,right))))
            pooled.append(features.masked_fill(~visible[:,None,:],-torch.inf).amax(-1))
        return self.head(torch.cat(pooled,-1)).squeeze(-1)


@dataclass(frozen=True)
class Entry:
    word: str
    remaining: tuple
    score: float = 0.
    letter_log_probs: tuple = ()


def conditions(actor,observations,length):
    assert not actor.training and not torch.is_grad_enabled()
    tokens,contexts=actor.encoder(observations)
    return torch.stack([actor._single_word_conditions(tokens[i],contexts[i],obs,length) for i,obs in enumerate(observations)])

def beam(actor,observations,length,width=10):
    context=conditions(actor,observations,length)
    beams=[[Entry('',tuple(obs['rack'][chr(65+i)] for i in range(26))) ] for obs in observations]
    for position in range(length):
        owners=[i for i,b in enumerate(beams) for e in b];entries=[e for b in beams for e in b]
        ids=torch.tensor([[27]+[ord(c)-65 for c in e.word] for e in entries],device=context.device)
        masks=torch.tensor([[c>0 for c in e.remaining]+[False] for e in entries],device=context.device)
        logits=actor.prefix_logits(ids,context[owners],torch.ones_like(ids,dtype=torch.bool))[:,-1]
        values=logits.masked_fill(~masks,-torch.inf).log_softmax(-1).cpu().tolist()
        children=[[] for _ in observations]
        for owner,parent,probs in zip(owners,entries,values):
            for letter,count in enumerate(parent.remaining):
                if not count:continue
                remaining=list(parent.remaining);remaining[letter]-=1
                children[owner].append(Entry(parent.word+chr(65+letter),tuple(remaining),parent.score+probs[letter],parent.letter_log_probs+(probs[letter],)))
        beams=[sorted(b,key=lambda e:(-e.score,e.word))[:width] for b in children]
    return [[dict(word=e.word,score=e.score,letter_log_probs=list(e.letter_log_probs)) for e in b] for b in beams]

def mechanically_check(candidates,rack,length):
    for c in candidates:
        w=c['word'];assert len(w)==length and all('A'<=x<='Z' for x in w)
        assert all(w.count(chr(65+i))<=count for i,count in enumerate(rack))
        assert len(c['letter_log_probs'])==length and math.isfinite(c['score'])
        assert abs(sum(c['letter_log_probs'])-c['score'])<1e-7


def encode(words,width=9):
    data=''.join(w.ljust(width,'[') for w in words).encode('ascii')
    ids=torch.from_numpy(np.frombuffer(data,np.uint8).astype(np.int64)-65).reshape(-1,width).cuda()
    return ids,ids!=26

@torch.inference_mode()
def score(model,words,width=9):
    model.eval()
    return [v for i in range(0,len(words),512) for v in model(*encode(words[i:i+512],width)).tolist()]


def configure():
    assert torch.cuda.is_available()
    torch.set_num_threads(1)
    torch.set_default_dtype(torch.float32)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    torch.backends.cudnn.benchmark = False


def rank(model, lists):
    words=sorted({w for cs in lists for w,v in cs})
    logits=dict(zip(words,score(model,words),strict=True))
    assert all(math.isfinite(v) for v in logits.values())
    rows=[]
    for cs in lists:
        assert len({w for w,v in cs})==len(cs) and list(cs)==sorted(cs,key=lambda kv:(-kv[1],kv[0]))
        triples=[(w,v,logits[w]) for w,v in cs]
        rows.append(dict(beam=triples,generator=cs[0][0],cnn=max(triples,key=lambda t:t[2])[0]))
    return rows

MANIFEST = Path(__file__).resolve().parents[1] / 'configs/frozen-anagram/checkpoints.json'

def load_pair(seed):
    models = {}
    for row in json.loads(MANIFEST.read_text()):
        if row['seed'] != seed:
            continue
        path = MANIFEST.parents[2] / row['path']
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != row['sha256']:
                raise ValueError(f'Weight digest mismatch for {path}')
        state = torch.load(path, map_location='cpu', weights_only=True)
        role = row['role']
        model = Generator(ModelConfig(**state['model_config'])) if role == 'generator' else Recognizer(256)
        model.load_state_dict(state['model'], strict=True)
        models[role] = model.eval().requires_grad_(False).cuda()
    return models['generator'], models['recognizer']


def observation(rack):
    return dict(rack=dict(zip(string.ascii_uppercase, rack, strict=True)), board={}, pool_size=0,
                last_action=None, validation=None, board_revision=0, step_index=0, elapsed_time=0.,
                remaining_time=1000000., status='active')


@torch.inference_mode()
def generate(pair, racks, length, width=50):
    if length not in LENGTHS or width < 1 or any(sum(r)<length for r in racks):
        raise ValueError('Invalid rack, length, or width')
    lists = beam(pair[0], [observation(r) for r in racks], length, width)
    for rack, candidates in zip(racks, lists, strict=True):
        mechanically_check(candidates, rack, length)
    return rank(pair[1], [[(c['word'], c['score']) for c in group] for group in lists])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, choices=(11,22,33), required=True)
    parser.add_argument('--racks', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--width', type=int, choices=(10,25,50), default=50)
    args = parser.parse_args()
    configure()
    models = load_pair(args.seed)
    records = [json.loads(line) for line in args.racks.read_text().splitlines()]
    with args.output.open('x') as out:
        for n in LENGTHS:
            active = [r for r in records if sum(r['rack']) >= n]
            for i in range(0,len(active),32):
                batch = active[i:i+32]
                for r, ranked in zip(batch, generate(models,[r['rack'] for r in batch],n,args.width),strict=True):
                    print(json.dumps(dict(id=f"{r['rack_id']}:{n}", **ranked)),file=out)

