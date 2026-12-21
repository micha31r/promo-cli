import email
import imaplib
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from email import policy
from email.message import EmailMessage
from email.utils import parseaddr
from html.parser import HTMLParser
from urllib import parse

IMAP_HOST = "imap.gmail.com"
# Gmail files many discounts outside Promotions, such as a voucher for completing a survey or
# a code for the next stay in a message from a host. It ignores the % sign, and "off" alone
# matches far too much, so the common percentages are spelled out.
DEFAULT_QUERY = (
    "category:promotions OR "
    "subject:(gift OR bonus OR reward OR offer OR off) OR "
    'voucher OR coupon OR discount OR "promo code" OR '
    '"5% off" OR "10% off" OR "15% off" OR "20% off" OR "25% off" OR '
    '"30% off" OR "40% off" OR "50% off"'
)
LIST_CHUNK = 500
FETCH_CHUNK = 50
HEAD_CHARS = 20_000
FINE_PRINT_CHARS = 2000

SECOND_LEVEL_LABELS = {
    "ac",
    "co",
    "com",
    "edu",
    "gov",
    "ne",
    "net",
    "or",
    "org",
}
SKIPPED_TAGS = {
    "head",
    "script",
    "style",
    "title",
}
LINE_BREAK_TAGS = {
    "address",
    "article",
    "blockquote",
    "br",
    "div",
    "footer",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hr",
    "li",
    "p",
    "section",
    "table",
    "tr",
}

# Promo emails pad their preview text with invisible characters.
INVISIBLE = re.compile(
    "[­͏؜ᅟᅠ឴឵᠎"
    "​-‏‪-‮⁠-⁤ㅤ﻿ﾠ]"
)
FOOTER = re.compile(
    r"unsubscribe|view (this email |it )?(in|on) (your |a )?(web )?browser|privacy policy"
    r"|all rights reserved|(manage|update) (your )?(email )?preferences|you('re| are) receiving"
    r"|©|copyright",
    re.IGNORECASE,
)
FINE_PRINT = re.compile(
    r"expir|valid|through|thru|until|\bends?\b|ending|last (day|chance)|offer|code|coupon|promo"
    r"|%|\$|£|€|exclu|\d{1,2}/\d{1,2}"
    r"|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d",
    re.IGNORECASE,
)
LIST_ENTRY = re.compile(r'^\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$')


@dataclass
class Ref:
    uid: str
    id: str
    received: datetime


@dataclass
class Email:
    id: str
    sender: str
    address: str
    domain: str
    subject: str
    received: str
    text: str


class Mailbox:
    def __init__(self, imap: imaplib.IMAP4_SSL):
        self.imap = imap

    def search(self, query: str) -> list[str]:
        status, data = self.imap.uid("SEARCH", "X-GM-RAW", quote(query))
        check(status, data)
        return data[0].decode().split()

    def find(self, query: str) -> list[Ref]:
        uids = self.search(query)

        refs = []
        for start in range(0, len(uids), LIST_CHUNK):
            chunk = ",".join(uids[start : start + LIST_CHUNK])
            status, data = self.imap.uid("FETCH", chunk, "(X-GM-MSGID INTERNALDATE)")
            check(status, data)
            refs.extend(parse_ref(line) for line in data if isinstance(line, bytes))
        return refs

    def fetch(self, refs: list[Ref]) -> list[Email]:
        by_id = {ref.id: ref for ref in refs}
        emails = []
        for start in range(0, len(refs), FETCH_CHUNK):
            chunk = ",".join(ref.uid for ref in refs[start : start + FETCH_CHUNK])
            status, data = self.imap.uid("FETCH", chunk, "(X-GM-MSGID BODY.PEEK[])")
            check(status, data)

            for part in data:
                if not isinstance(part, tuple):
                    continue
                match = re.search(rb"X-GM-MSGID (\d+)", part[0])
                if not match:
                    raise RuntimeError("Gmail sent a message without its id.")
                ref = by_id[format(int(match.group(1)), "x")]
                emails.append(parse_email(part[1], ref))
        return emails


@contextmanager
def connect(address: str, app_password: str):
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    try:
        imap.login(address, app_password)
        status, data = imap.select(all_mail_name(imap), readonly=True)
        check(status, data)
        yield Mailbox(imap)
    finally:
        try:
            imap.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


def all_mail_name(imap: imaplib.IMAP4_SSL) -> str:
    """
    Gmail localizes the All Mail folder name, so find it by its \\All flag.
    """
    status, data = imap.list()
    check(status, data)

    for line in data:
        match = LIST_ENTRY.match(line.decode())
        if match and "\\All" in match.group("flags").split():
            return match.group("name")
    raise RuntimeError("Couldn't find Gmail's All Mail folder.")


def search_query(query: str, days: int) -> str:
    return f"({query}) newer_than:{days}d"


def check(status: str, data: list) -> None:
    if status != "OK":
        raise RuntimeError(f"Gmail returned an error: {data}")


def quote(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def parse_ref(line: bytes) -> Ref:
    text = line.decode()
    uid = re.search(r"UID (\d+)", text).group(1)
    message_id = int(re.search(r"X-GM-MSGID (\d+)", text).group(1))
    internal_date = re.search(r'INTERNALDATE "([^"]+)"', text).group(1).strip()

    return Ref(
        uid=uid,
        id=format(message_id, "x"),
        received=datetime.strptime(internal_date, "%d-%b-%Y %H:%M:%S %z"),
    )


def parse_email(raw: bytes, ref: Ref) -> Email:
    message = email.message_from_bytes(raw, policy=policy.default)
    name, address = parseaddr(str(message.get("From", "")))
    subject = " ".join(str(message.get("Subject", "")).split())

    return Email(
        id=ref.id,
        sender=f"{name} <{address}>" if name else address,
        address=address.lower(),
        domain=registered_domain(address),
        subject=subject,
        received=ref.received.date().isoformat(),
        text=trim(body_text(message)),
    )


def message_link(account: str, message_id: str) -> str:
    """
    Opens the email itself in Gmail. The address in the path picks the right account
    when several are signed in.
    """
    user = parse.quote(account, safe="@")
    return f"https://mail.google.com/mail/u/{user}/#all/{message_id}"


def registered_domain(address: str) -> str:
    """
    Reduce a sender like news@email.nike.com to nike.com, so one store's mailing
    subdomains group together.
    """
    host = address.rpartition("@")[2].lower().strip(".")
    labels = host.split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL_LABELS:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def body_text(message: EmailMessage) -> str:
    html_part = message.get_body(preferencelist=("html",))
    if html_part is not None:
        return html_to_text(part_content(html_part))

    plain_part = message.get_body(preferencelist=("plain",))
    if plain_part is not None:
        return part_content(plain_part)
    return ""


def part_content(part: EmailMessage) -> str:
    try:
        return part.get_content()
    except (LookupError, UnicodeDecodeError):
        payload = part.get_payload(decode=True) or b""
        return payload.decode("utf-8", errors="replace")


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pieces = []
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIPPED_TAGS:
            self.skipping += 1
        elif tag == "img":
            alt = dict(attrs).get("alt") or ""
            if alt.strip():
                self.pieces.append(f" {alt} ")
        elif tag == "td":
            self.pieces.append(" ")

        if tag in LINE_BREAK_TAGS:
            self.pieces.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIPPED_TAGS:
            self.skipping = max(0, self.skipping - 1)
        if tag in LINE_BREAK_TAGS:
            self.pieces.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.pieces.append(data)


def html_to_text(html: str) -> str:
    extractor = TextExtractor()
    extractor.feed(html)
    extractor.close()
    return "".join(extractor.pieces)


def trim(text: str) -> str:
    """
    Keep the start of the email plus any later fine-print lines about dates, codes
    and prices, since that is where expiry dates usually are.
    """
    text = INVISIBLE.sub("", text).replace("\xa0", " ")

    lines = []
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        is_footer = FOOTER.search(line) and not FINE_PRINT.search(line)
        if line and not is_footer and (not lines or lines[-1] != line):
            lines.append(line)

    kept = []
    size = 0
    fine_print_size = 0
    for line in lines:
        if size < HEAD_CHARS:
            kept.append(line)
            size += len(line) + 1
        elif fine_print_size < FINE_PRINT_CHARS and FINE_PRINT.search(line):
            kept.append(line)
            fine_print_size += len(line) + 1
    return "\n".join(kept)
