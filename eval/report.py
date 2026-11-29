"""Writes eval/out/results.md and the charts from the latest run and eval/out/history.jsonl.

    python -m eval.report               # latest tag in history
    python -m eval.report --tag v1

Charts (eval/out/*.png): per-label F1 by model, clean vs stt, latency local vs cloud, and the
evolution across --model-tag runs on the same (frozen) benchmark.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from eval.common import (  # noqa: E402
    BENCH, LABELS, OUT, SPLITS, bench_hashes, frozen_status, load_calls, load_turns, read_jsonl,
)

HATCH = {"clean": None, "stt": "////", "stt_ft": "...."}
SPLIT_NAME = {"clean": "clean text", "stt": "STT, stock whisper base.en", "stt_ft": "STT, fine-tuned whisper (live path)"}
from eval.leak_guard import LEAKED_FILE, load_leaked  # noqa: E402

INFLATION_FLAG = 0.02  # full-set micro-F1 this far above leak-free is flagged

# Reference palette (dataviz skill), light mode, categorical slots in fixed order.
# Color follows the model everywhere; the stt split is the same color with a 45° hatch.
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3de"
SLOTS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
MODEL_ORDER = ["finetuned", "base", "rules", "gemini-decision-1", "gemini-neon"]
PRETTY = {"finetuned": "fine-tuned (local)", "base": "base (local)", "rules": "rules (local)",
          "gemini-decision-1": "Gemini Decision 1 (cloud)", "gemini-neon": "Gemini 4 Neon (cloud)",
          "gold-labels": "gold labels (formula only)"}


def ordered(models) -> list[str]:
    known = [m for m in MODEL_ORDER if m in models]
    return known + sorted(m for m in models if m not in MODEL_ORDER and m != "gold-labels")


def color(model: str) -> str:
    if model in MODEL_ORDER:
        return SLOTS[MODEL_ORDER.index(model)]
    return SLOTS[5 + (sum(map(ord, model)) % 3)]  # plugins: slots 6-8, stable per name


def pretty(m: str) -> str:
    return PRETTY.get(m, m)


def _style(ax) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _fig(w: float, h: float):
    fig = plt.figure(figsize=(w, h), dpi=150, facecolor=SURFACE)
    return fig


HEADER_IN, FOOT_IN = 1.25, 0.5  # inches reserved above (title, subtitle, legend, panel title) and below


def _title(fig, title: str, sub: str = "") -> None:
    h = fig.get_figheight()
    fig.text(0.01, 1 - 0.1 / h, title, ha="left", va="top", fontsize=12, color=INK, weight="bold")
    if sub:
        fig.text(0.01, 1 - 0.4 / h, sub, ha="left", va="top", fontsize=9, color=INK2)


def _box(fig, left: float, width: float) -> list[float]:
    h = fig.get_figheight()
    return [left, FOOT_IN / h, width, 1 - (HEADER_IN + FOOT_IN) / h]


def _legend(fig, handles) -> None:
    h = fig.get_figheight()
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.005, 1 - 0.62 / h), ncol=min(len(handles), 5),
               frameon=False, fontsize=8, labelcolor=INK, handlelength=1.6, columnspacing=1.4)


# ---------------------------------------------------------------------------- charts

def chart_per_label(turn: dict, path: Path) -> None:
    models = ordered(turn["models"])
    splits = [s for s in SPLITS if any(s in turn["models"][m] for m in models)]
    fig = _fig(10, 0.42 * len(LABELS) * max(1, len(models)) ** 0.5 + HEADER_IN + FOOT_IN)
    _title(fig, "Per-label F1 by model", "Held-out benchmark. Panels: " + " | ".join(SPLIT_NAME[s] for s in splits))
    n = len(models)
    h = 0.8 / max(n, 1)
    width = 0.74 / len(splits) - 0.03
    for k, split in enumerate(splits):
        ax = fig.add_axes(_box(fig, 0.2 + k * (width + 0.03), width))
        _style(ax)
        for j, m in enumerate(models):
            met = turn["models"][m].get(split)
            if not met:
                continue
            ys = [i + (j - (n - 1) / 2) * h for i in range(len(LABELS))]
            vals = [met["per_label"][l]["f1"] for l in LABELS]
            ax.barh(ys, vals, height=h, color=color(m), edgecolor=SURFACE, linewidth=1.5, hatch=HATCH[split])
            for y, v in zip(ys, vals):
                if v == 0:  # an empty bar would read as missing data
                    ax.text(0.01, y, "0", va="center", fontsize=7, color=color(m))
        ax.set_yticks(range(len(LABELS)))
        ax.set_yticklabels(LABELS if k == 0 else [""] * len(LABELS), color=INK)
        ax.invert_yaxis()
        ax.set_xlim(0, 1)
        ax.set_title(split, loc="left", fontsize=10, color=INK)
    _legend(fig, [Patch(facecolor=color(m), label=pretty(m)) for m in models])
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


def chart_clean_vs_stt(turn: dict, path: Path) -> None:
    models = ordered(turn["models"])
    metrics = [("micro_f1", "micro-F1"), ("exact_match", "exact match"),
               ("lookalike_false_alarm", "look-alike false alarms (lower is better)")]
    splits = [s for s in SPLITS if any(s in turn["models"][m] for m in models)]
    fig = _fig(10, 0.35 * len(splits) * len(models) + 0.3 * len(models) + HEADER_IN + FOOT_IN)
    _title(fig, "Clean text vs STT transcripts",
           "The same rows spoken over a phone line; hatched = stock whisper base.en, dotted = fine-tuned whisper")
    for k, (key, label) in enumerate(metrics):
        ax = fig.add_axes(_box(fig, 0.2 + k * 0.27, 0.24))
        _style(ax)
        for j, m in enumerate(models):
            bh = 0.8 / len(splits)
            for s_i, split in enumerate(splits):
                met = turn["models"][m].get(split)
                if not met:
                    continue
                v = met["micro"]["f1"] if key == "micro_f1" else met[key]
                y = j + (s_i - (len(splits) - 1) / 2) * bh
                ax.barh(y, v, height=bh * 0.95, color=color(m), edgecolor=SURFACE, linewidth=1.5, hatch=HATCH[split])
                ax.text(v + 0.015, y, f"{v:.2f}", va="center", fontsize=7.5, color=INK2)
        ax.set_yticks(range(len(models)))
        ax.set_yticklabels([pretty(m) for m in models] if k == 0 else [""] * len(models), color=INK)
        ax.invert_yaxis()
        ax.set_xlim(0, 1.12)
        ax.set_title(label, loc="left", fontsize=9, color=INK)
    _legend(fig, [Patch(facecolor="#bdbcb6", hatch=HATCH[s], label=SPLIT_NAME[s]) for s in splits])
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


def chart_latency(turn: dict, path: Path) -> None:
    models = ordered(turn["models"])
    rows = []
    for m in models:
        lat = [turn["models"][m][s]["latency_ms"] for s in SPLITS if s in turn["models"][m]]
        if not lat:
            continue
        p50 = statistics.mean(x["p50"] for x in lat)
        p95 = statistics.mean(x["p95"] for x in lat)
        rows.append((m, turn["models"][m][next(iter(turn["models"][m]))].get("where", "local"), p50, p95))
    fig = _fig(10, 0.6 * len(rows) + HEADER_IN + FOOT_IN + 0.2)
    _title(fig, "Latency per caller turn: local vs cloud",
           "Bar = p50, tick = p95, log scale. Local models answer on the laptop; cloud = Gemini API round trip.")
    ax = fig.add_axes(_box(fig, 0.24, 0.72))
    _style(ax)
    for j, (m, where, p50, p95) in enumerate(rows):
        ax.barh(j, max(p50, 0.01), height=0.5, color=color(m), edgecolor=SURFACE, linewidth=1.5)
        ax.plot([max(p95, 0.01)] * 2, [j - 0.3, j + 0.3], color=INK, linewidth=2)
        ax.text(max(p95, 0.01) * 1.25, j, f"p50 {ms(p50)} ms · p95 {ms(p95)} ms · {where}",
                va="center", fontsize=8, color=INK2)
    ax.set_xscale("log")
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    hi = max([r[3] for r in rows] + [1.0])
    ax.set_xlim(min([max(r[2], 0.01) for r in rows] + [1.0]) / 3, hi * 40)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([pretty(r[0]) for r in rows], color=INK)
    ax.invert_yaxis()
    ax.set_xlabel("milliseconds", color=INK2, fontsize=9)
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


def latest_history(level: str, bench: str) -> tuple[list[str], dict]:
    """Latest line per (tag, model, split) on this benchmark version; tags in first-seen order."""
    path = OUT / "history.jsonl"
    if not path.exists():
        return [], {}
    tags, latest = [], {}
    for h in read_jsonl(path):
        if h.get("level") != level or h.get("bench") != bench:
            continue
        if h["tag"] not in tags:
            tags.append(h["tag"])
        latest[(h["tag"], h["model"], h["split"])] = h
    return tags, latest


def chart_evolution(tags: list[str], latest: dict, path: Path) -> None:
    # "base" is a different model per run (Qwen3-0.6B, LFM2.5-350M): a line through it would mislead
    models = ordered({m for (_, m, _) in latest if m != "base"})
    fig = _fig(10, 3.2 + HEADER_IN + FOOT_IN)
    _title(fig, "Evolution across model versions (same frozen benchmark)",
           "micro-F1 per --model-tag run (fine-tuned model and rules); solid = all turns, dashed hollow = leak-free subset")
    for k, split in enumerate(("clean", "stt")):
        ax = fig.add_axes(_box(fig, 0.07 + k * 0.47, 0.42))
        _style(ax)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        for m in models:
            pts = [(i, latest[(t, m, split)]["micro_f1"]) for i, t in enumerate(tags) if (t, m, split) in latest]
            if not pts:
                continue
            xs, ys = zip(*pts)
            ax.plot(xs, ys, color=color(m), linewidth=2, marker="o", markersize=6,
                    markeredgecolor=SURFACE, markeredgewidth=1.5, label=pretty(m))
            ax.text(xs[-1] + 0.08, ys[-1], f"{ys[-1]:.2f}", va="center", fontsize=8, color=INK2)
            lf = [(i, latest[(t, m, split)]["lf_micro_f1"]) for i, t in enumerate(tags)
                  if (t, m, split) in latest and "lf_micro_f1" in latest[(t, m, split)]]
            if lf:
                lx, ly = zip(*lf)
                ax.plot(lx, ly, color=color(m), linewidth=1.5, linestyle=(0, (3, 2)), marker="o", markersize=6,
                        markerfacecolor=SURFACE, markeredgecolor=color(m), markeredgewidth=1.5)
                if abs(ly[-1] - ys[-1]) >= 0.02:
                    ax.text(lx[-1] + 0.08, ly[-1], f"{ly[-1]:.2f}", va="center", fontsize=8, color=INK2)
        ax.set_xticks(range(len(tags)))
        ax.set_xticklabels(tags, color=INK)
        ax.set_xlim(-0.4, max(len(tags) - 1, 0) + 0.6)
        ax.set_ylim(0, 1)
        ax.set_title(split, loc="left", fontsize=10, color=INK)
    _legend(fig, [plt.Line2D([], [], color=color(m), linewidth=2, marker="o", label=pretty(m)) for m in models]
            + [plt.Line2D([], [], color=INK2, linewidth=1.5, linestyle=(0, (3, 2)), marker="o",
                          markerfacecolor=SURFACE, markeredgecolor=INK2, label="leak-free subset")])
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


# The pitch chart: every version of both students on the live chain (stt_ft), leak-free.
VERSIONS = ["base", "it4", "E2", "v3", "E4"]
FAMILIES = {  # family -> version -> (run tag, model inside the run)
    "Qwen3-0.6B": {"base": ("qwen06-e4", "base"), "it4": ("qwen06-it4", "finetuned"), "E2": ("qwen06-e2", "finetuned"),
                   "v3": ("qwen06-v3", "finetuned"), "E4": ("qwen06-e4", "finetuned")},
    "LFM2.5-350M": {"base": ("lfm350-e4", "base"), "E2": ("lfm350-e2", "finetuned"), "v3": ("lfm350-v3", "finetuned"),
                    "E4": ("lfm350-e4", "finetuned")},
}
FAMILY_COLOR = {"Qwen3-0.6B": SLOTS[0], "LFM2.5-350M": SLOTS[3]}
FINAL = ("Qwen3-0.6B", "v3")


def pitch_points() -> dict:
    cache: dict[str, dict] = {}
    pts: dict[str, dict] = {}
    for fam, vers in FAMILIES.items():
        for v, (tag, m) in vers.items():
            p = OUT / "runs" / tag / "turn_metrics.json"
            if not p.exists():
                continue
            cache.setdefault(tag, json.loads(p.read_text()))
            x = cache[tag]["models"].get(m, {}).get("stt_ft", {}).get("leak_free")
            if x:
                pts.setdefault(fam, {})[v] = (x["micro"]["f1"], x["lookalike_false_alarm"], x["n"])
    return pts


def chart_pitch(path: Path) -> bool:
    pts = pitch_points()
    if not pts:
        return False
    rules = None
    for tag in ("qwen06-v3", "qwen06-e4"):
        p = OUT / "runs" / tag / "turn_metrics.json"
        if p.exists():
            r = json.loads(p.read_text())["models"].get("rules", {}).get("stt_ft", {}).get("leak_free")
            if r:
                rules = (r["micro"]["f1"], r["lookalike_false_alarm"])
                break
    n = next(iter(next(iter(pts.values())).values()))[2]
    lat = sorted((OUT / "latency").glob("*.json"))
    lat_txt = ""
    if lat:
        d = json.loads(lat[-1].read_text())["models"]
        q = [m["p50_ms"] for k, m in d.items() if k.startswith(("qwen", "it4"))]
        l = [m["p50_ms"] for k, m in d.items() if k.startswith("lfm")]
        if q and l:
            lat_txt = f"; per turn: Qwen3-0.6B ~{statistics.median(q):.0f} ms, LFM2.5-350M ~{statistics.median(l):.0f} ms"
    fig = _fig(10, 3.6 + HEADER_IN + FOOT_IN)
    _title(fig, "From base model to the final tagger: every version on the live chain",
           f"Leak-free benchmark ({n} turns), fine-tuned whisper transcripts (stt_ft){lat_txt}")
    panels = [(0, "micro-F1 (higher is better)", (0, 1.0)), (1, "look-alike false alarms (lower is better; trained versions)", (0, 0.35))]
    for k, (idx, label, ylim) in enumerate(panels):
        ax = fig.add_axes(_box(fig, 0.07 + k * 0.49, 0.41))
        _style(ax)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        if rules:
            ax.axhline(rules[idx], color=SLOTS[2], linewidth=1.2, linestyle=(0, (4, 3)))
            ax.text(len(VERSIONS) - 0.55, rules[idx], "rules tagger", va="bottom", ha="right", fontsize=7.5, color=INK2)
        if idx == 1:
            ax.axhline(0.10, color=INK2, linewidth=1, linestyle=(0, (1, 2)))
            ax.text(-0.35, 0.10, "target <= 10%", va="bottom", fontsize=7.5, color=INK2)
        ends = []
        for fam, vals in pts.items():
            vs = [v for v in VERSIONS if v in vals and not (idx == 1 and v == "base")]
            xs = [VERSIONS.index(v) for v in vs]
            ys = [vals[v][idx] for v in vs]
            for (x0, y0), (x1, y1) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):  # a skipped version: thin dashed
                ax.plot([x0, x1], [y0, y1], color=FAMILY_COLOR[fam], linewidth=2 if x1 - x0 == 1 else 1.2,
                        linestyle="-" if x1 - x0 == 1 else (0, (3, 2)))
            ax.plot(xs, ys, color=FAMILY_COLOR[fam], linestyle="none", marker="o", markersize=6,
                    markeredgecolor=SURFACE, markeredgewidth=1.5)
            ends.append((xs[-1], ys[-1]))
        if len(ends) == 2 and abs(ends[0][1] - ends[1][1]) < (0.03 if idx == 0 else 0.015):  # keep end labels apart
            hi, lo = sorted(ends, key=lambda e: -e[1])
            offs = {id(hi): 0.018 if idx == 0 else 0.008, id(lo): -0.018 if idx == 0 else -0.008}
            ends = [(x, y, offs[id(e)]) for e in ends for x, y in [e]]
        else:
            ends = [(x, y, 0.0) for x, y in ends]
        for x, y, dy in ends:
            ax.text(x + 0.1, y + dy, f"{y:.0%}" if idx == 1 else f"{y:.2f}", va="center", fontsize=8, color=INK2)
        fam, v = FINAL
        if fam in pts and v in pts[fam]:
            y = pts[fam][v][idx]
            ax.plot([VERSIONS.index(v)], [y], marker="o", markersize=15, markerfacecolor="none",
                    markeredgecolor=INK, markeredgewidth=1.6)
            ax.annotate("final model" + (f"\n{y:.0%}" if idx == 1 else f"\n{y:.2f}"), (VERSIONS.index(v), y),
                        xytext=(0, 18 if idx == 0 else -30), textcoords="offset points", ha="center", fontsize=8,
                        color=INK)
        ax.set_xticks(range(len(VERSIONS)))
        ax.set_xticklabels(VERSIONS, color=INK)
        ax.set_xlim(-0.4, len(VERSIONS) - 0.4)
        ax.set_ylim(*ylim)
        if idx == 1:
            ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
        ax.set_title(label, loc="left", fontsize=10, color=INK)
    _legend(fig, [plt.Line2D([], [], color=FAMILY_COLOR[f], linewidth=2, marker="o", label=f"{f} student") for f in pts]
            + [plt.Line2D([], [], color=SLOTS[2], linewidth=1.2, linestyle=(0, (4, 3)), label="rules tagger"),
               plt.Line2D([], [], color=INK, marker="o", markersize=9, markerfacecolor="none", linestyle="none",
                          label="final model (Qwen3-0.6B v3)")])
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return True


# ---------------------------------------------------------------------------- markdown

def ms(x: float) -> str:
    return f"{x:.2f}" if x < 1 else f"{x:.1f}" if x < 100 else f"{x:.0f}"


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def f2(x: float) -> str:
    return f"{x:.2f}"


def bench_section(bench: dict) -> list[str]:
    clean, stt = load_turns("clean"), load_turns("stt")
    kinds = Counter(r["kind"] for r in clean)
    labels = Counter(l for r in clean for l in r["labels"])
    calls = load_calls()
    lines = ["## Benchmark", ""]
    state = ("**frozen** on " + str(bench.get("frozen_on")) if bench["frozen"] and bench["matches"]
             else "**not frozen yet** (labels awaiting review): numbers are provisional"
             if not bench["frozen"] else "**modified after freezing**: not comparable with frozen runs")
    lines += [f"- Status: {state}. Hash: turns `{bench['turns']}`, calls `{bench['calls']}`.",
              f"- Turn level: {len(clean)} caller turns, {kinds['scam']} scam, {kinds['lookalike']} real look-alike, "
              f"{kinds['smalltalk']} small talk; {sum(1 for r in clean if not r['labels'])} with no tactic.",
              "- Positives per tactic: " + ", ".join(f"{l} {labels[l]}" for l in LABELS) + "."]
    if stt:
        w = [r["stt"]["wer"] for r in stt]
        voices = len({r["stt"]["voice"] for r in stt})
        lines.append(f"- `stt` split: the same {len(stt)} rows spoken by macOS `say` ({voices} voices, 145-235 wpm), "
                     f"degraded to an 8 kHz mu-law phone line with noise (SNR 12-28 dB), transcribed by faster-whisper "
                     f"base.en int8. Word error rate vs the clean text: mean {statistics.mean(w):.2f}, "
                     f"median {statistics.median(w):.2f} (number formatting such as \"€500\" counts as errors).")
    mf = BENCH / "stt_ft_manifest.json"
    if mf.exists() and load_turns("stt_ft"):
        man = json.loads(mf.read_text())
        chk = man.get("audio_check", {})
        lines.append(f"- `stt_ft` split: the same audio (same text, voice, rate, SNR and noise seed; {chk.get('identical')}/"
                     f"{chk.get('n')} stock transcripts reproduced word for word) through the fine-tuned whisper the live "
                     f"path runs: `{Path(man['model_dir']).name}` (model.bin sha1 `{man['model_bin_sha1'][:12]}`), live "
                     f"decoding (beam 1, temperature 0, no prompt, no hotwords). Mean WER: turns "
                     f"{man['wer_mean']['turns']:.3f} vs stock {man['stock_wer_mean_same_scorer']['turns']:.3f}. "
                     "Not part of the frozen hash; scored unmasked.")
    lines.append(f"- Call level: {sum(c['is_scam'] for c in calls)} scam and {sum(not c['is_scam'] for c in calls)} "
                 "real look-alike scripts (P4 format, seconds per turn).")
    return lines + [""]


def comparison_section() -> list[str]:
    """Every scored run side by side, leak-free first: the fine-tuned model and its base of each run tag."""
    runs = sorted((OUT / "runs").glob("*/turn_metrics.json"), key=lambda p: p.stat().st_mtime)
    rows = []
    for p in runs:
        t = json.loads(p.read_text())
        prob = p.parent / "call_metrics_calls_v2_probrisk.json"
        pr = json.loads(prob.read_text()) if prob.exists() else {}
        for m in ("finetuned", "base"):
            x = t["models"].get(m)
            if not x or not x.get("clean", {}).get("leak_free"):
                continue
            src = next(iter(x.values())).get("source", "")
            gguf = src.split("(")[-1].split(",")[0].split("-> ")[-1].rstrip(")") if "(" in src else src
            cv = pr.get("models", {}).get(m, {})
            cell = lambda s: f"{cv[s]['scams_red_by_ask']}/5, {cv[s]['false_reds']}/5" if s in cv else "-"
            lf = lambda s: f2(x[s]["leak_free"]["micro"]["f1"]) if s in x and x[s].get("leak_free") else "-"
            al = lambda s: f2(x[s]["micro"]["f1"]) if s in x else "-"
            ft = x.get("stt_ft", {}).get("leak_free")
            load = x["clean"].get("host_load")
            rows.append(f"| {t['tag']} | {m} | `{gguf}` | {pct(ft['lookalike_false_alarm']) if ft else '-'} | "
                        f"{pct(ft['smalltalk_false_alarm']) if ft else '-'} | {f2(ft['micro']['r']) if ft else '-'} | "
                        f"{f2(ft['warn_recall']) if ft else '-'} | {lf('clean')} / {lf('stt')} / {lf('stt_ft')} | "
                        f"{al('clean')} / {al('stt')} / {al('stt_ft')} | {pct(ft['exact_match']) if ft else '-'} | "
                        f"{ms(x['clean']['latency_ms']['p50'])}{f' (load {load[0]:g})' if load else ''} | "
                        f"{cell('clean')} · {cell('stt')} · {cell('stt_ft')} |")
    if not rows:
        return []
    n_lf = next(json.loads(p.read_text())["leak_free"]["n_excluded"] for p in reversed(runs)
                if json.loads(p.read_text()).get("leak_free"))
    return ["## Model comparison (leak-free first)", "", "![every version on the live chain](pitch.png)", "",
            f"Leak-free = the benchmark without the {n_lf} turns any training set touched (`data/bench/leaked_turns.json`). "
            "Splits: clean / stt (stock whisper base.en) / stt_ft (fine-tuned whisper, the live path). calls_v2 = the "
            "sealed second call set with the probability RiskTracker (functions branch, see each run's "
            "`call_metrics_calls_v2_probrisk.json`): scams red by the money ask, false reds.", "",
            "Headline: look-alike and small-talk false alarms on stt_ft (the live chain), leak-free, against the v3 "
            "target, without losing recall. Latency is provisional unless a dedicated latency pass says otherwise "
            "(load = 1-min load average when the run ended; an empty laptop sits near 2-4).", "",
            "| run | model | GGUF | look-alike FA (stt_ft) | small-talk FA (stt_ft) | micro recall (stt_ft) | "
            "warn recall (stt_ft) | micro-F1 leak-free (clean / stt / stt_ft) | micro-F1 all | exact (stt_ft) | "
            "p50 ms | calls_v2: red by ask, false reds (clean · stt · stt_ft) |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
            "| **v3 target** | | | **<= 10%** | **<= 12%** | **>= 0.90** | **>= 0.85** | | | | | not scored before the final pick |",
            ] + rows + [""]


def latency_section() -> list[str]:
    """The latest dedicated latency pass (eval/latency_pass.py), if any."""
    passes = sorted((OUT / "latency").glob("*.json"))
    if not passes:
        return ["## Latency", "", "No dedicated latency pass yet: every latency in this report is provisional "
                "(measured while other jobs ran; see the load figures).", ""]
    d = json.loads(passes[-1].read_text())
    out = ["## Latency (dedicated pass)", "",
           f"Pass `{d['at']}`: {d['requests_per_model']} requests per model, round-robin with a rotating order, same "
           f"request as the live path. Load average (1/5/15 min) before {d['load_before']}, after {d['load_after']}, "
           f"{d['cpus']} CPUs. Note: {d['note'] or '-'}.", "",
           "| model | p50 ms | p95 ms | mean ms | GGUF |", "|---|---|---|---|---|"]
    for name, m in d["models"].items():
        out.append(f"| {name} | {m['p50_ms']} | {m['p95_ms']} | {m['mean_ms']} | {m['source']} |")
    return out + [""]


def run_section(turn: dict, call: dict) -> list[str]:
    """What this run scored: the prompt (sha1 + the pinned copy) and each model's source."""
    out = ["## Run", ""]
    sp = turn.get("system_prompt") or call.get("system_prompt")
    if sp:
        out.append(f"- System prompt for the LLM taggers: sha1 `{sp['sha1'][:12]}` (full `{sp['sha1']}`), pinned copy "
                   f"`{sp['file']}`, taken from `{sp['source']}`.")
        if call.get("system_prompt") and call["system_prompt"]["sha1"] != sp["sha1"]:
            out.append(f"- **Warning**: the call eval used another prompt (sha1 `{call['system_prompt']['sha1'][:12]}`).")
    else:
        out.append("- System prompt: not recorded (run made before prompt pinning).")
    for m in ordered(turn["models"]):
        x = next(iter(turn["models"][m].values()))
        if x.get("source"):
            out.append(f"- {pretty(m)}: {x['source']}")
    return out + [""]


def leak_section(turn: dict) -> list[str]:
    """Full set vs leak-free subset, side by side (data/bench/leaked_turns.json)."""
    models = ordered(turn["models"])
    lf_any = [m for m in models for s in SPLITS if turn["models"][m].get(s, {}).get("leak_free")]
    if not lf_any:
        return []
    info = turn.get("leak_free", {})
    n_all = next(x["n"] for m in models for x in turn["models"][m].values())
    n_lf = next(x["leak_free"]["n"] for m in models for x in turn["models"][m].values() if x.get("leak_free"))
    data = load_leaked() if LEAKED_FILE.exists() else {}
    srcs = ", ".join(f"{x['name']} (`{x['file']}`, {x['rows']} rows)" for x in data.get("sources", []))
    out = ["## Turn level: full set vs leak-free subset", "",
           f"The leak-free subset leaves out the {info.get('n_excluded', n_all - n_lf)} benchmark turns that a training "
           f"set touched (shared 6-word run or Jaccard >= 0.5; `data/bench/leaked_turns.json`, from {srcs or '-'}). "
           "A model trained on such a set has seen those phrasings: its full-set number is inflated and the "
           "leak-free number is the fair one. The rules tagger never saw training data, so its gap (all minus "
           "leak-free) only says how easy the left-out turns are; a model's gap beyond the rules gap is the "
           "leak's effect.", "",
           f"| model | split | micro-F1, all {n_all} | micro-F1, leak-free {n_lf} | gap | gap beyond rules | "
           f"exact, all {n_all} | exact, leak-free {n_lf} | look-alike FA, all | look-alike FA, leak-free |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    rules_gap = {s: x["micro"]["f1"] - x["leak_free"]["micro"]["f1"]
                 for s, x in turn["models"].get("rules", {}).items() if x.get("leak_free")}
    flagged = []
    for m in models:
        for s in SPLITS:
            x = turn["models"][m].get(s)
            if not x or not x.get("leak_free"):
                continue
            lf = x["leak_free"]
            gap = x["micro"]["f1"] - lf["micro"]["f1"]
            excess = gap - rules_gap[s] if s in rules_gap and m != "rules" else None
            mark = " ⚠" if (excess if excess is not None else gap if m != "rules" else 0) > INFLATION_FLAG else ""
            if mark:
                flagged.append(f"{pretty(m)} ({s})")
            out.append(f"| {pretty(m)} | {s} | {f2(x['micro']['f1'])}{mark} | {f2(lf['micro']['f1'])} | {round(gap, 2) + 0.0:+.2f} | "
                       f"{f'{round(excess, 2) + 0.0:+.2f}' if excess is not None else '-'} | "
                       f"{pct(x['exact_match'])} | {pct(lf['exact_match'])} | {pct(x['lookalike_false_alarm'])} | "
                       f"{pct(lf['lookalike_false_alarm'])} |")
    if flagged:
        out += ["", f"⚠ Gap more than {INFLATION_FLAG:.2f} beyond the rules gap: " + ", ".join(flagged) +
                ". Read the full-set number as inflated by the leak."]
    return out + [""]


def turn_section(turn: dict) -> list[str]:
    models = ordered(turn["models"])
    n_all = next((x["n"] for m in models for x in turn["models"][m].values()), 0)
    out = [f"## Turn level, full set ({n_all} turns)", "",
           "| model | split | micro-F1 | macro-F1 | exact match | look-alike false alarm | warn recall | "
           "warn false alarm | parse fail | p50 ms | p95 ms |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for m in models:
        for s in SPLITS:
            x = turn["models"][m].get(s)
            if not x:
                continue
            out.append(f"| {pretty(m)} | {s} | {f2(x['micro']['f1'])} | {f2(x['macro_f1'])} | {pct(x['exact_match'])} | "
                       f"{pct(x['lookalike_false_alarm'])} | {pct(x['warn_recall'])} | {pct(x['warn_false_alarm'])} | "
                       f"{pct(x['parse_fail_rate'])} | {ms(x['latency_ms']['p50'])} | {ms(x['latency_ms']['p95'])} |")
    masked = {s: turn["models"][models[0]][s].get("masked_pairs", 0) for s in SPLITS
              if models and s in turn["models"][models[0]]}
    for s, n_m in masked.items():
        if n_m:
            rows_m = turn["models"][models[0]][s].get("masked_rows", 0)
            out += ["", f"`{s}` split: {n_m} (row, tactic) pairs in {rows_m} rows are masked because whisper destroyed "
                    "the evidence (docs/CONTRACT.md review rules). They count as neither hit nor miss, exact match "
                    "compares the unmasked tactics only, and the warn metrics skip those rows."]
    if models and "stt_ft" in turn["models"][models[0]]:
        out += ["", "`stt_ft` split: scored **unmasked**. The masks were judged on the stock whisper transcripts and apply "
                "to `stt` only; where the fine-tuned whisper keeps evidence that stock whisper lost, it counts."]
    skipped = {k: v for k, v in turn.get("skipped", {}).items() if k not in turn["models"]}
    if skipped:
        out += ["", "Skipped: " + "; ".join(f"{pretty(k)} ({v})" for k, v in skipped.items()) + "."]
    out += ["", "![per-label F1](per_label_f1.png)", "", "![clean vs stt](clean_vs_stt.png)", "",
            "![latency](latency.png)", ""]
    for s in SPLITS:
        have = [m for m in models if s in turn["models"][m]]
        if not have:
            continue
        out += [f"### Per tactic, {s} split (precision / recall / F1)", "",
                "| tactic | n | " + " | ".join(pretty(m) for m in have) + " |",
                "|---|---|" + "---|" * len(have)]
        for l in LABELS:
            cells = []
            for m in have:
                p = turn["models"][m][s]["per_label"][l]
                cells.append(f"{p['p']:.2f} / {p['r']:.2f} / **{p['f1']:.2f}**")
            out.append(f"| {l} | {turn['models'][have[0]][s]['per_label'][l]['support']} | " + " | ".join(cells) + " |")
        out.append("")
    return out


def call_section(call: dict, callset: str = "calls", tracker_note: str = "") -> list[str]:
    if not call:
        return []
    models = (["gold-labels"] if "gold-labels" in call["models"] else []) + ordered(call["models"])
    ids = {c["id"] for c in load_calls(callset)}
    leaked = [k for k in (load_leaked().get("call_turns", []) if LEAKED_FILE.exists() else [])
              if k.split("#")[0] in ids]
    n_calls_leaked = len({k.split("#")[0] for k in leaked})
    b = call.get("bench", {})
    if callset == "calls":
        out = ["## Call level", ""]
    else:
        state = (f"frozen on {b.get('frozen_on')}, hash `{b.get('hash')}`" if b.get("frozen") and b.get("matches")
                 else f"**not frozen** (hash `{b.get('hash')}`)" if not b.get("frozen") else "**modified after freezing**")
        out = [f"## Call level, second held-out set (`data/{callset}`)" + (", probability tracker" if tracker_note else ""),
               "", f"{len(ids)} calls written after the v2 training data, with no 6-word run shared with any training file "
               f"(checked with `eval/leak_guard.py overlap`); {state}. Sealed: its errors never go back to the model agent "
               f"(`data/{callset}/README.md`)." + (f" Risk formula: {tracker_note}." if tracker_note else ""), ""]
    if leaked:
        out += [f"{n_calls_leaked} of {len(ids)} calls contain a turn a training set touched "
                f"({len(leaked)} turns, `data/bench/leaked_turns.json`; column \"leaked turns\" below). Too few calls "
                "would remain for a leak-free call view, so read call results of a model trained on a listed set "
                "as optimistic.", ""]
    out += [
           f"Scripts through the tagger + `server.risk.RiskTracker` ({call.get('risk_api')} API). "
           "Lead = seconds between the moment the level was known (end of the caller turn + tagger latency) "
           "and the end of the first money/code/pickup ask, when Oma has to answer. 0 = on the ask itself. "
           "`gold labels` feeds the scripts' own labels: it tests the formula, not a model. No OTP simulation.", "",
           "| model | split | scams red | red by the ask | warned | false reds | false warnings | median red lead s | min red lead s | median warning lead s |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for m in models:
        for s in SPLITS:
            x = call["models"][m].get(s)
            if not x:
                continue
            out.append(f"| {pretty(m)} | {s} | {x['scams_red']}/{x['n_scam']} | {x['scams_red_by_ask']}/{x['n_scam']} | "
                       f"{x['scams_warned']}/{x['n_scam']} | {x['false_reds']}/{x['n_real']} | {x['false_warnings']}/{x['n_real']} | "
                       f"{x['red_lead_s_median']} | {x['red_lead_s_min']} | {x['warn_lead_s_median']} |")
    focus = next((m for m in ("finetuned", "rules") if m in call["models"]), None)
    if focus:
        out += ["", f"Per call, {pretty(focus)}:", "",
                "| call | scam | split | final | ask turn | first warning turn | red turn | red lead s | leaked turns |",
                "|---|---|---|---|---|---|---|---|---|"]
        for s in SPLITS:
            for c in call["models"][focus].get(s, {}).get("calls", []):
                lk = ", ".join(str(n) for n in sorted(int(k.split("#")[1]) for k in leaked
                                                    if k.split("#")[0] == c["id"])) or "-"
                out.append(f"| {c['id']} | {'yes' if c['is_scam'] else 'no'} | {s} | {c['final_level']} | "
                           f"{c['ask_turn'] if c['ask_turn'] is not None else '-'} | "
                           f"{c['warn_turn'] if c['warn_turn'] is not None else '-'} | "
                           f"{c['red_turn'] if c['red_turn'] is not None else '-'} | "
                           f"{c['red_lead_s'] if c['red_lead_s'] is not None else '-'} | {lk} |")
    return out + [""]


def evolution_section(tags: list[str], latest: dict) -> list[str]:
    if not tags:
        return []
    out = ["## Evolution across model versions", "",
           "Only runs on this exact benchmark version (same hash) are compared.", "",
           "![evolution](evolution.png)", "",
           "| tag | model | prompt | clean micro-F1 | stt micro-F1 | stt micro-F1, leak-free | stt_ft micro-F1 | "
           "stt_ft micro-F1, leak-free | stt exact match | stt exact, leak-free | stt look-alike false alarm |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for t in tags:
        for m in ordered({mm for (tt, mm, _) in latest if tt == t}):
            c, s = latest.get((t, m, "clean")), latest.get((t, m, "stt"))
            sha = (s or c or {}).get("prompt_sha1") or "-"
            lf = f2(s["lf_micro_f1"]) if s and "lf_micro_f1" in s else "-"
            lfx = pct(s["lf_exact_match"]) if s and "lf_exact_match" in s else "-"
            ft = latest.get((t, m, "stt_ft"))
            ftv = f2(ft["micro_f1"]) if ft else "-"
            ftl = f2(ft["lf_micro_f1"]) if ft and "lf_micro_f1" in ft else "-"
            out.append(f"| {t} | {pretty(m)} | `{sha}` | {f2(c['micro_f1']) if c else '-'} | {f2(s['micro_f1']) if s else '-'} | "
                       f"{lf} | {ftv} | {ftl} | {pct(s['exact_match']) if s else '-'} | {lfx} | "
                       f"{pct(s['lookalike_false_alarm']) if s else '-'} |")
    sets = {h.get("leak_set") for h in latest.values() if "lf_micro_f1" in h}
    if len(sets) > 1:
        out += ["", "⚠ The leak-free columns were computed with different versions of `data/bench/leaked_turns.json`; "
                "rerun `python -m eval.run_turn_eval --model-tag <tag> --rescore` for the older tags."]
    return out + [""]


DEFINITIONS = """## Metric definitions
- **micro-F1 / macro-F1**: over the 10 tactics, a tactic is on when p >= 0.5 (docs/CONTRACT.md).
- **exact match**: the predicted tactic set equals the gold set (both empty counts).
- **look-alike false alarm**: share of real look-alike turns where the model adds a tactic the gold labels don't have.
- **warn recall**: of the turns that on their own reach orange/red with the gold labels (current `server.risk`
  formula, fresh call), the share where the model's output also does.
- **warn false alarm**: of the real look-alike and small-talk turns that stay green with the gold labels, the share
  the model pushes to orange/red on their own.
- **STT masks**: on the `stt` split, (row, tactic) pairs whose evidence whisper destroyed are left out of every
  metric above; the gold label itself stays in the data.
- **parse fail**: output that isn't the contract JSON object (counted as all zeros). Request errors are separate.
- **latency**: wall time per turn on this laptop; cloud = full API round trip.
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tag", default="", help="run to report (default: latest in history)")
    ap.add_argument("--out-dir", default="", help="write results.md and charts here (default eval/out)")
    args = ap.parse_args()
    bench = frozen_status()
    hashes = bench_hashes()
    tag = args.tag
    if not tag:
        runs = sorted((OUT / "runs").glob("*/turn_metrics.json"), key=lambda p: p.stat().st_mtime)
        if not runs:
            raise SystemExit("no runs yet: python -m eval.run_turn_eval --model-tag v1")
        tag = runs[-1].parent.name
    run_dir = OUT / "runs" / tag
    turn = json.loads((run_dir / "turn_metrics.json").read_text())
    call = json.loads((run_dir / "call_metrics.json").read_text()) if (run_dir / "call_metrics.json").exists() else {}

    dest = Path(args.out_dir) if args.out_dir else OUT
    dest.mkdir(parents=True, exist_ok=True)
    chart_per_label(turn, dest / "per_label_f1.png")
    chart_clean_vs_stt(turn, dest / "clean_vs_stt.png")
    chart_latency(turn, dest / "latency.png")
    pitch = chart_pitch(dest / "pitch.png")
    tags, latest = latest_history("turn", hashes["turns"])
    if tags:
        chart_evolution(tags, latest, dest / "evolution.png")

    lines = ["# Snitch benchmark results", "",
             f"Run `{tag}`, report written {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by "
             "`eval/run_all.sh`. Models: " + ", ".join(pretty(m) for m in ordered(turn["models"])) + ".", ""]
    call_v2 = json.loads((run_dir / "call_metrics_calls_v2.json").read_text()) \
        if (run_dir / "call_metrics_calls_v2.json").exists() else {}
    call_v2p = json.loads((run_dir / "call_metrics_calls_v2_probrisk.json").read_text()) \
        if (run_dir / "call_metrics_calls_v2_probrisk.json").exists() else {}
    lines += bench_section(bench) + comparison_section() + latency_section() + run_section(turn, call) \
        + leak_section(turn) \
        + turn_section(turn) + call_section(call) \
        + call_section(call_v2, "calls_v2") + call_section(call_v2p, "calls_v2", call_v2p.get("risk_source", "")) \
        + evolution_section(tags, latest)
    lines.append(DEFINITIONS)
    (dest / "results.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {dest / 'results.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
