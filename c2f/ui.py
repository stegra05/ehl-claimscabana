"""Terminal formatting for the CLI: colors, rules, step logs, the pricing table.

Colors are disabled automatically when stdout is not a TTY or NO_COLOR is set, so
piping the play loop into a file keeps it readable.
"""

import os
import shutil
import sys
import textwrap
from datetime import datetime

ENABLED = sys.stdout.isatty() and not os.environ.get("NO_COLOR")

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN, GREY = (
    "\033[31m",
    "\033[32m",
    "\033[33m",
    "\033[34m",
    "\033[35m",
    "\033[36m",
    "\033[90m",
)


def paint(text: str, *styles: str) -> str:
    return f"{''.join(styles)}{text}{RESET}" if ENABLED and styles else text


def width() -> int:
    return min(shutil.get_terminal_size((120, 24)).columns, 160)


def say(msg: str, style: str = "") -> None:
    stamp = paint(datetime.now().strftime("%H:%M:%S"), GREY)
    print(f"{stamp} {paint(msg, style) if style else msg}", flush=True)


def step(msg: str, since_last: float, total: float) -> None:
    timing = paint(f"+{since_last:.1f}s / {total:.1f}s", GREY)
    say(f"{paint('✓', GREEN)} {msg} {timing}")


def rule(title: str, style: str = BOLD) -> None:
    """A full-width horizontal rule with the title inline."""
    label = f" {title} "
    bar = "─" * max(3, width() - len(label) - 4)
    print(f"\n{paint('──' + label, style)}{paint(bar, GREY)}", flush=True)


def note(msg: str, style: str = "") -> None:
    print(f"  {paint(msg, style) if style else msg}", flush=True)


def kv(pairs: dict[str, object]) -> None:
    """One indented line of key=value pairs, keys dimmed."""
    note("  ".join(f"{paint(k, GREY)}={v}" for k, v in pairs.items()))


def _cov_color(p: float) -> str:
    return GREEN if p >= 0.85 else YELLOW if p >= 0.5 else RED


def _sigma_color(s: float) -> str:
    return GREEN if s <= 0.25 else YELLOW if s <= 0.45 else RED


def pricing_table(items, estimates, subs) -> None:
    """One row per line item: what we believe about t, and what we submit."""
    prefix = f"{'POS':>3}  {'QTY':>8} {'UNIT':<5} {'COV':>5} {'MEDIAN':>9} {'SIG':>5}  "
    head = prefix + f"{'CHARGE a':>9} {'LIMIT b':>9}  "
    desc_w = max(20, width() - len(head))
    print(paint(head + "DESCRIPTION", BOLD), flush=True)
    for i, e, s in zip(items, estimates, subs, strict=True):
        star = paint("*", CYAN) if e.stated_value is not None else " "
        desc = i.description.replace("\n", " ")[:desc_w]
        print(
            f"{i.position:>3}{star} {i.quantity:>8.2f} {paint(f'{i.unit:<5}', GREY)}"
            f" {paint(f'{e.p_covered:>5.2f}', _cov_color(e.p_covered))}"
            f" {e.median:>9.0f} {paint(f'{e.sigma:>5.2f}', _sigma_color(e.sigma))}"
            f"  {paint(f'{s.charge:>9.2f}', BOLD, CYAN)} {paint(f'{s.limit:>9.2f}', MAGENTA)}"
            f"  {paint(desc, GREY)}",
            flush=True,
        )
    total_a, total_b = sum(s.charge for s in subs), sum(s.limit for s in subs)
    label = f"{'TOTAL':<{len(prefix)}}"
    print(
        f"{paint(label, BOLD)}{paint(f'{total_a:>9.2f}', BOLD, CYAN)}"
        f" {paint(f'{total_b:>9.2f}', BOLD, MAGENTA)}",
        flush=True,
    )
    stated = sum(e.stated_value is not None for e in estimates)
    if stated:
        note(paint(f"* {stated} item(s) with a stated fair value", CYAN))


def reasoning(estimates) -> None:
    wrap = textwrap.TextWrapper(
        width=width() - 8, initial_indent="", subsequent_indent=" " * 8, max_lines=3
    )
    for e in estimates:
        text = wrap.fill(e.reasoning.replace("\n", " ")) if e.reasoning else "(none)"
        print(f"  {paint(f'{e.position:>3}', BOLD)}  {paint(text, GREY)}", flush=True)
