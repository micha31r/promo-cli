from datetime import datetime, timezone
from email.message import EmailMessage

from promo import gmail

REF = gmail.Ref(
    uid="7",
    id="18c2f0a1b2c3d4e5",
    received=datetime(2026, 12, 17, 9, 30, tzinfo=timezone.utc),
)


def make_email(html: str | None = None, plain: str | None = None) -> bytes:
    message = EmailMessage()
    message["From"] = "Nike <news@email.nike.com>"
    message["Subject"] = "Holiday   sale  starts now"
    if plain is not None:
        message.set_content(plain)
    if html is not None:
        if plain is None:
            message.set_content(html, subtype="html")
        else:
            message.add_alternative(html, subtype="html")
    return message.as_bytes()


def test_html_to_text_skips_styles_and_keeps_image_alt_text():
    html = """
    <html><head><title>Nike</title><style>.a { color: red; }</style></head>
    <body><table><tr><td>Take</td><td>25% off</td></tr></table>
    <img src="x.png" alt="Use code SNOW25"><p>Shop now</p>
    <script>track()</script></body></html>
    """

    text = gmail.trim(gmail.html_to_text(html))

    assert text == "Take 25% off\nUse code SNOW25\nShop now"


def test_trim_removes_invisible_padding_footer_lines_and_repeats():
    text = "Big sale‌͏ ‌\nBig sale\nUnsubscribe here\n© 2026 Nike"

    assert gmail.trim(text) == "Big sale"


def test_trim_keeps_fine_print_after_the_head():
    filler = "\n".join(f"Product line {number} with a long description" for number in range(600))
    text = f"{filler}\nSome closing words\nOffer valid through 12/31/2026."

    trimmed = gmail.trim(text)

    assert len(trimmed) < gmail.HEAD_CHARS + gmail.FINE_PRINT_CHARS
    assert "Offer valid through 12/31/2026." in trimmed
    assert "Some closing words" not in trimmed


def test_trim_keeps_footer_lines_that_carry_an_expiry_date():
    assert gmail.trim("Unsubscribe | Offer expires Dec 24") == "Unsubscribe | Offer expires Dec 24"


def test_registered_domain_groups_mailing_subdomains():
    assert gmail.registered_domain("news@email.nike.com") == "nike.com"
    assert gmail.registered_domain("deals@mail.argos.co.uk") == "argos.co.uk"
    assert gmail.registered_domain("hi@uniqlo.com") == "uniqlo.com"


def test_parse_email_prefers_html_and_reads_headers():
    raw = make_email(html="<p>25% off with SNOW25</p>", plain="View in browser")

    parsed = gmail.parse_email(raw, REF)

    assert parsed.sender == "Nike <news@email.nike.com>"
    assert parsed.address == "news@email.nike.com"
    assert parsed.domain == "nike.com"
    assert parsed.subject == "Holiday sale starts now"
    assert parsed.received == "2026-12-17"
    assert parsed.text == "25% off with SNOW25"


def test_parse_email_falls_back_to_plain_text():
    parsed = gmail.parse_email(make_email(plain="Free shipping this week"), REF)

    assert parsed.text == "Free shipping this week"


def test_parse_ref_reads_gmail_ids_as_hex():
    line = (
        b'12 (X-GM-MSGID 1786543210987654322 '
        b'INTERNALDATE " 7-Dec-2026 18:04:11 +0000" UID 4521)'
    )

    ref = gmail.parse_ref(line)

    assert ref.uid == "4521"
    assert ref.id == format(1786543210987654322, "x")
    assert ref.received.date().isoformat() == "2026-12-07"


def test_message_link_opens_the_email_in_its_account():
    link = gmail.message_link("you@gmail.com", "18c2f0a1b2c3d4e5")

    assert link == "https://mail.google.com/mail/u/you@gmail.com/#all/18c2f0a1b2c3d4e5"


def test_all_mail_name_is_found_by_its_flag():
    class FakeImap:
        def list(self):
            return "OK", [
                b'(\\HasNoChildren) "/" "INBOX"',
                b'(\\All \\HasNoChildren) "/" "[Gmail]/Tous les messages"',
            ]

    assert gmail.all_mail_name(FakeImap()) == '"[Gmail]/Tous les messages"'


def test_quote_escapes_quotes_in_the_search():
    assert gmail.quote('from:"Nike" newer_than:30d') == '"from:\\"Nike\\" newer_than:30d"'
