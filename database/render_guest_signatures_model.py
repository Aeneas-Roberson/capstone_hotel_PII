"""Render guest signatures with a pretrained handwriting-synthesis RNN (Graves 2013).

Uses the MIT-licensed PyTorch port vickianand/handwriting-synthesis, cloned to
vendor/handwriting-synthesis (or the folder in $HANDWRITING_SYNTHESIS_DIR), run in a
separate Python 3.12 environment with torch installed:

    python database/render_guest_signatures_model.py BATCH_DIR --sample 18
    python database/render_guest_signatures_model.py BATCH_DIR --replace

Signatures are keyed by person_id (same as render_guest_signatures.py), and every
random choice comes from SEED + person_id, so a re-run reproduces the same files.
Neatness comes from the model's sampling bias; the style label also sets slant,
width and the signature form (full name or first initial + last name).
All signatures are black ink with no underline.
"""
import argparse
import os
import hashlib
import json
import pickle
import random
import shutil
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
REPO = Path(os.environ.get('HANDWRITING_SYNTHESIS_DIR', ROOT / 'vendor' / 'handwriting-synthesis'))
OUT = ROOT / 'output' / 'guest_signatures'
RENDER_VERSION = 'guest-signature-model-v2'
SEED = 'guest-signatures-model-2026'
MAX_STEPS = 900
MAX_TRIES = 12

sys.path.insert(0, str(REPO))
import utils  # noqa: E402  (repo's utils, for the encoder class)
from model import HandWritingSynthRNN  # noqa: E402

STYLES = {'sloppy': 0.36, 'rounded': 0.30, 'deliberate': 0.34}
INK_NAME, INK = 'black', '#1c1c22'


class EncoderOnly(pickle.Unpickler):
    """The shipped encoder pickle may only rebuild utils.OneHotEncoder."""
    def find_class(self, module, name):
        if (module, name) == ('utils', 'OneHotEncoder'):
            return utils.OneHotEncoder
        raise pickle.UnpicklingError(f'blocked {module}.{name}')


def load():
    enc = EncoderOnly(open(REPO / 'data' / 'one_hot_encoder.pkl', 'rb')).load()
    model = HandWritingSynthRNN()
    model.load_state_dict(torch.load(REPO / 'data' / 'model_files' / 'handwriting_cond_best.pt',
                                     map_location='cpu', weights_only=True))
    return enc, model.eval()


def model_text(text, enc):
    """Characters the model never learned (mostly rare capitals) are written lowercase."""
    known = {c for c, i in enc.char_to_idx.items() if i < enc.n_char - 1}
    return ''.join(c if c in known else c.lower() if c.lower() in known else c for c in text)


def plan(person_id, first, last):
    r = random.Random(int(hashlib.sha256(f'{SEED}:{person_id}'.encode()).hexdigest(), 16))
    style = r.choices(list(STYLES), weights=list(STYLES.values()))[0]
    if style == 'sloppy':
        form = r.choices(['full', 'initial_last'], weights=[1, 1])[0]
        p = dict(bias=r.uniform(0.0, 0.6), slant=r.uniform(0.15, 0.45), x_scale=r.uniform(0.55, 0.75),
                 line_width=r.uniform(1.6, 2.4), rotate=r.uniform(-0.09, 0.03))
    elif style == 'rounded':
        form = 'full'
        p = dict(bias=r.uniform(0.9, 1.8), slant=r.uniform(-0.15, 0.05), x_scale=r.uniform(0.8, 0.95),
                 line_width=r.uniform(1.8, 2.6), rotate=r.uniform(-0.04, 0.04))
    else:
        form = r.choices(['full', 'initial_last'], weights=[5, 1])[0]
        p = dict(bias=r.uniform(2.0, 4.0), slant=r.uniform(0.0, 0.2), x_scale=r.uniform(0.7, 0.85),
                 line_width=r.uniform(1.2, 1.8), rotate=r.uniform(-0.03, 0.01))
    text = f'{first} {last}' if form == 'full' else f'{first[0]}{r.choice([" ", ". "])}{last}'
    return dict(person_id=person_id, first_name=first, last_name=last, style=style, form=form, text=text,
                ink=INK_NAME, ink_hex=INK, torch_seed=r.randrange(2**31), **p)


@torch.no_grad()
def sample(model, onehot, bias, gen):
    """One sentence, Graves-style; stops at the first pen lift after the window passes the text."""
    U = onehot.shape[0]
    c_seq = torch.cat((onehot, onehot.new_zeros(2, onehot.shape[1]))).unsqueeze(0)
    c_mask = torch.zeros(1, U + 2)
    c_mask[0, :U] = 1
    x = torch.zeros(1, 1, 3)
    states, window, kappa = None, torch.zeros(1, onehot.shape[1]), torch.zeros(1, model.n_gaussians_window, 1)
    pts, done_at = [], None
    for step in range(MAX_STEPS):
        e, log_pi, mu, sigma, rho, states, window, kappa, attn = model.forward(x, c_seq, c_mask, states, window, kappa)
        pen = (torch.rand(1, generator=gen) < e[-1, 0]).float()
        probs = (log_pi[-1, 0] * (1 + bias)).softmax(-1)
        k = torch.multinomial(probs, 1, generator=gen).item()
        m = mu[-1, 0].view(-1, 2)[k]
        s = (sigma[-1, 0] / np.exp(1 + bias)).view(-1, 2)[k]
        r = rho[-1, 0, k].clamp(-0.95, 0.95)
        z1, z2 = torch.randn(2, generator=gen)
        dx = m[0] + s[0] * z1
        dy = m[1] + s[1] * (r * z1 + torch.sqrt(1 - r * r) * z2)
        if not torch.isfinite(dx + dy):
            return None
        pts.append((float(pen), float(dx), float(dy)))
        x = torch.tensor([[[float(pen), float(dx), float(dy)]]])
        if done_at is None and attn['phi_list'][-1][0].argmax().item() >= U:
            done_at = step
        if done_at is not None and (pen.item() == 1 or step - done_at > 12):
            return np.array(pts)
    return None


def strokes(points):
    """Offsets -> list of (N, 2) absolute polylines, y up."""
    xy = np.cumsum(points[:, 1:], axis=0)
    out, start = [], 0
    for i in np.where(points[:, 0] == 1)[0].tolist() + [len(points) - 1]:
        if i + 1 - start > 1:
            out.append(xy[start:i + 1])
        start = i + 1
    return out


def plausible(lines, text):
    allp = np.concatenate(lines)
    w, h = np.ptp(allp[:, 0]), np.ptp(allp[:, 1])
    # A one-line name is much wider than tall; a runaway sample curls down the page.
    return h > 0 and w / h > max(1.6, 0.18 * len(text)) and w / max(len(text), 1) < 20


def shape(lines, p):
    """Slant, width and rotation turn written text into a signature-like gesture."""
    lines = [l.copy() for l in lines]
    allp = np.concatenate(lines)
    cy = allp[:, 1].mean()
    c, s = np.cos(p['rotate']), np.sin(p['rotate'])
    for l in lines:
        l[:, 0] = l[:, 0] * p['x_scale'] + (l[:, 1] - cy) * p['slant']
        l[:] = l @ np.array([[c, s], [-s, c]])
    return lines


def draw(lines, p, path):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    allp = np.concatenate(lines)
    w, h = np.ptp(allp[:, 0]), np.ptp(allp[:, 1])
    fig = plt.figure(figsize=(max(2.0, 1.4 * w / h), 1.4), dpi=150)
    ax = fig.add_axes([0, 0, 1, 1])
    for l in lines:
        ax.plot(l[:, 0], l[:, 1], color=p['ink_hex'], lw=p['line_width'], alpha=0.92,
                solid_capstyle='round', solid_joinstyle='round')
    ax.set_aspect('equal')
    ax.axis('off')
    fig.savefig(path, transparent=True, bbox_inches='tight', pad_inches=0.08)
    plt.close(fig)


def guests(records):
    seen = {}
    for rec in records:
        p = rec['primary_profile']
        seen.setdefault(p['person_id'], (p['first_name'], p['last_name'], 'primary'))
        g = rec.get('additional_guest')
        if g:
            seen.setdefault(g['person_id'], (g['first_name'], g['last_name'], 'additional'))
    return [(pid, *v) for pid, v in seen.items()]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('batch_dir')
    ap.add_argument('--sample', type=int, help='render N guests into guest_signatures_sample (styles interleaved)')
    ap.add_argument('--replace', action='store_true', help='allow replacing an existing output folder')
    args = ap.parse_args()

    batch = Path(args.batch_dir).resolve()
    records = [json.loads(l) for l in (batch / 'reservations.jsonl').read_text().splitlines()]
    plans = [dict(plan(pid, f, l), role=role) for pid, f, l, role in guests(records)]
    out = OUT
    if args.sample:
        by_style = {}
        for pl in plans:
            by_style.setdefault(pl['style'], []).append(pl)
        plans = [pl for grp in zip(*by_style.values()) for pl in grp][:args.sample]
        out = OUT.parent / 'guest_signatures_sample'
    if out.exists():
        if not args.replace:
            raise SystemExit(f'{out} exists; pass --replace to re-render it.')
        shutil.rmtree(out)
    out.mkdir(parents=True)

    torch.set_num_threads(1)  # deterministic CPU math
    enc, model = load()
    rows, errors = [], []
    for pl in plans:
        written = model_text(pl['text'], enc)
        onehot = enc.one_hot([written])[0]
        lines = None
        for attempt in range(MAX_TRIES):
            gen = torch.Generator().manual_seed(pl['torch_seed'] + attempt)
            pts = sample(model, onehot, pl['bias'], gen)
            if pts is not None and plausible(strokes(pts), written):
                lines = strokes(pts)
                break
        if lines is None:
            errors.append({'person_id': pl['person_id'], 'text': written, 'error': f'no plausible sample in {MAX_TRIES} tries'})
            continue
        path = out / f"{pl['person_id']}.png"
        draw(shape(lines, pl), pl, path)
        rows.append({**{k: v for k, v in pl.items() if k != 'ink_hex'}, 'model_text': written, 'attempt': attempt,
                     'file': str(path.relative_to(ROOT)), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        print(f"{len(rows):3d} {pl['style']:10s} b={pl['bias']:.2f} try={attempt} {written}", flush=True)

    with (out / 'manifest.jsonl').open('w') as f:
        f.writelines(json.dumps(r, sort_keys=True) + '\n' for r in rows)
    summary = {'render_version': RENDER_VERSION, 'seed': SEED, 'source_batch': batch.name,
               'model': 'vickianand/handwriting-synthesis handwriting_cond_best.pt (MIT)',
               'guests': len(plans), 'rendered': len(rows), 'errors': errors,
               'lowercased_capitals': [r['person_id'] for r in rows if r['model_text'] != r['text']],
               'styles': {s: sum(r['style'] == s for r in rows) for s in STYLES}}
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps({k: v for k, v in summary.items() if k != 'lowercased_capitals'}, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
