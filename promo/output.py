import codecs
import os
import sys
import termios
import tty
from typing import Callable

from rich.console import Console

NAME = "[bold magenta]promo-cli[/]"

# soft_wrap leaves line wrapping to the terminal, so text pastes cleanly.
console = Console(highlight=False, soft_wrap=True)
error_console = Console(stderr=True, highlight=False, soft_wrap=True)


def say(text: str = "", indent: int = 0) -> None:
    console.print(" " * indent + text)


def heading(text: str) -> None:
    console.print(f"\n[bold]{text}[/]")


def done(text: str, indent: int = 0) -> None:
    console.print(f"{' ' * indent}[green]✓[/] {text}")


def note(text: str, indent: int = 0) -> None:
    console.print(f"{' ' * indent}[dim]{text}[/]")


def fail(text: str, indent: int = 0) -> None:
    error_console.print(f"{' ' * indent}[red]✗[/] {text}")


def error(text: str) -> None:
    error_console.print(text)


def ask(prompt: str) -> str:
    return console.input(prompt).strip()


def ask_secret(prompt: str) -> str:
    console.print(prompt, end="")
    if not sys.stdin.isatty():
        return input()

    descriptor = sys.stdin.fileno()
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def read_char() -> str:
        while True:
            data = os.read(descriptor, 1)
            if not data:
                return ""
            text = decoder.decode(data)
            if text:
                return text

    def write(text: str) -> None:
        console.file.write(text)
        console.file.flush()

    saved_mode = termios.tcgetattr(descriptor)
    try:
        tty.setcbreak(descriptor)
        return read_masked(read_char, write)
    finally:
        termios.tcsetattr(descriptor, termios.TCSADRAIN, saved_mode)


def read_masked(read_char: Callable[[], str], write: Callable[[str], None]) -> str:
    """
    Read a line one character at a time, echoing * for each one. An empty string from
    read_char means end of input.
    """
    chars = []
    while True:
        char = read_char()
        if char in ("\n", "\r", ""):
            write("\n")
            return "".join(chars)

        if char in ("\x7f", "\b"):
            if chars:
                chars.pop()
                write("\b \b")
        elif char == "\x15":
            write("\b \b" * len(chars))
            chars.clear()
        elif char == "\x1b":
            skip_escape_sequence(read_char)
        elif char.isprintable():
            chars.append(char)
            write("*")


def skip_escape_sequence(read_char: Callable[[], str]) -> None:
    """
    Consume the rest of a key such as an arrow (ESC [ A), so its letters stay out of
    the password.
    """
    introducer = read_char()
    if introducer not in ("[", "O"):
        return
    while True:
        char = read_char()
        if not char or "@" <= char <= "~":
            return


def confirm(question: str, default: bool = True) -> bool:
    hint = "[dim]\\[Y/n][/]" if default else "[dim]\\[y/N][/]"
    answer = ask(f"{question} {hint} ").lower()
    if not answer:
        return default
    return answer.startswith("y")


def status(text: str):
    return console.status(f"[dim]{text}[/]")
