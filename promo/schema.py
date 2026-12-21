"""
The structure Claude returns for a batch of emails. Claude reads each description as the
definition of its field, so the descriptions are written to Claude.
"""

MAX_TAGS = 6
MAX_SOURCES = 3
PERIODS = [
    "week",
    "month",
    "year",
]

# Claude sets each flag for every offer. The descriptions appear in Claude's schema and in
# `promo list --help`, so both always define a flag the same way.
FLAGS = {
    "sitewide": "applies to everything the store sells",
    "free_shipping": "includes free shipping",
    "free_gift": "includes a free gift or item",
    "rewards": "gives points, store credit, a voucher or cashback to use later",
    "multi_buy": "needs more than one item, such as buy one get one; a bundle sold as one "
    "product doesn't count",
    "new_customers": "only for a first order or a new account, so past customers can't use it",
    "no_current_plan": "only for someone without a current membership or plan, so past "
    "members qualify",
    "members": "needs a membership, a loyalty account or signing in",
    "subscription": "applies to a recurring plan or subscription",
    "annual_plan": "needs a yearly plan or commitment",
    "referral": "needs someone's referral link or code",
    "verification": "needs proof of status, such as student, teacher, military or healthcare",
    "payment_method": "needs a specific card, bank or payment method",
    "trade_in": "needs trading in an item",
    "in_store": "redeemable only in a physical store",
    "app": "redeemable only in the store's app",
    "competition": "gives only a chance to win, such as a prize draw; an offer that also has a "
    "sure benefit doesn't count",
}


def nullable_range(description: str) -> dict:
    return {
        "type": ["object", "null"],
        "description": description,
        "properties": {
            "min": {
                "type": ["number", "null"],
                "description": 'The lowest value, or null for "up to".',
            },
            "max": {
                "type": "number",
                "description": "The highest value. It equals min for a single value.",
            },
        },
        "required": ["min", "max"],
        "additionalProperties": False,
    }


PRICE = {
    "type": ["object", "null"],
    "description": (
        "The new price of a plan, product or bundle, or null when the offer takes money or "
        'a percentage off without naming a price. For "$0.99/month for 4 months, then '
        '$8.99/month": {"now": 0.99, "usual": 8.99, "recurring_period": "month", '
        '"periods_at_offer_price": 4}. For "Was $199, now $149": {"now": 149, "usual": 199, '
        '"recurring_period": null, "periods_at_offer_price": null}.'
    ),
    "properties": {
        "now": {
            "type": "number",
            "description": "The price the offer gives.",
        },
        "usual": {
            "type": ["number", "null"],
            "description": (
                "The price without the offer: the regular or renewal price the email gives, "
                "or the one your research finds when the email gives none. Use null when it "
                "differs between the products the offer covers."
            ),
        },
        "recurring_period": {
            "enum": [*PERIODS, None],
            "description": (
                "How often the price is charged, for a subscription or plan, or null for "
                "a one-off price."
            ),
        },
        "periods_at_offer_price": {
            "type": ["number", "null"],
            "description": (
                "How many of those periods are charged at the offer price before the usual "
                "price applies, or null when the email gives no limit."
            ),
        },
    },
    "required": [
        "now",
        "usual",
        "recurring_period",
        "periods_at_offer_price",
    ],
    "additionalProperties": False,
}

OFFER_FIELDS = {
    "store": {
        "type": "string",
        "description": (
            'The brand name a shopper would use, such as "Nike". Use the same name for '
            "every offer from one store."
        ),
    },
    "title": {
        "type": "string",
        "description": (
            "The deal in at most 50 characters: the main benefit first, then any extras. "
            "Leave out the store name, which is shown beside it. For example, "
            '"$0.99/month for 4 months + $20 voucher".'
        ),
    },
    "code": {
        "type": ["string", "null"],
        "description": "The code to enter at checkout, exactly as written, or null.",
    },
    "price": PRICE,
    "percent_off": nullable_range(
        'The percentage off that the email states, or null. "25% off" is {"min": 25, '
        '"max": 25}, "30-50% off" is {"min": 30, "max": 50}, and "up to 60% off" is '
        '{"min": null, "max": 60}.'
    ),
    "amount_off": nullable_range(
        "The money off that the email states, as a range in the same way as percent_off, "
        "or null."
    ),
    "credit": {
        "type": ["number", "null"],
        "description": (
            "Money the user is sure to get for a later purchase or back in their pocket, "
            "such as a voucher for next time, a gift card, cashback or a referral reward, or "
            "null. Money off this purchase belongs in amount_off. Leave out prizes, points, "
            "and credit that comes with the plan at its usual price; describe points in the "
            "title or conditions."
        ),
    },
    "min_spend": {
        "type": ["number", "null"],
        "description": "The order total the offer needs, or null.",
    },
    "currency": {
        "type": ["string", "null"],
        "description": (
            'The ISO 4217 code of the amounts in this offer, such as "AUD", or null when it '
            "has none. Work it out from the symbol, the store's country and the email."
        ),
    },
    "starts": {
        "type": ["string", "null"],
        "description": (
            "The first day of the offer as YYYY-MM-DD, when that is after the email arrived, "
            "or null."
        ),
    },
    "expires": {
        "type": ["string", "null"],
        "description": (
            "The last day this offer works as YYYY-MM-DD, or null when no email gives one. "
            'Count "ends tonight" or "48 hours only" from the day the email arrived. An end '
            'at midnight, such as "12:00 am on Jan 1", makes the day before the last day.'
        ),
    },
    "conditions": {
        "type": "string",
        "description": (
            'What else the user must do or know to use the offer, in a few words, such as '
            '"Online only" or "Renews at $8.99/month", or an empty string.'
        ),
    },
    "excludes": {
        "type": "string",
        "description": (
            'The products and people the offer leaves out, such as "Jordan, gift cards" or '
            '"Current members", or an empty string.'
        ),
    },
    "flags": {
        "type": "object",
        "description": (
            "Facts the user filters offers by. Set each one to true or false, judging from "
            "the whole email."
        ),
        "properties": {
            name: {"type": "boolean", "description": description}
            for name, description in FLAGS.items()
        },
        "required": list(FLAGS),
        "additionalProperties": False,
    },
    "tags": {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            f"3 to {MAX_TAGS} lowercase words the user might search for, naming the products "
            'and their synonyms, such as "shoes", "sneakers" and "footwear".'
        ),
    },
    "comparison": {
        "type": ["string", "null"],
        "description": (
            "What your research found, in one or two sentences of at most 40 words, or null "
            "for an offer you didn't research. Start with the saving against the usual price. "
            "Then say what any extra adds that the usual plan or product lacks. Name a rival "
            "only when it has the better deal, and state only what the email or your sources "
            'support. For example: "Saves $30 over 3 months against the usual $15. The plan '
            'only streams films, while the $10 credit buys one to keep."'
        ),
    },
    "sources": {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            f"The addresses of up to {MAX_SOURCES} pages that support the comparison, or an "
            "empty list."
        ),
    },
    "replaces": {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            "The ids of the saved offers that this offer repeats or improves on, or an empty "
            "list."
        ),
    },
}

BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "emails": {
            "type": "array",
            "description": "One entry for every email in the batch.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "The email's id, from emails.json.",
                    },
                    "offers": {
                        "type": "array",
                        "description": "The offers in this email, or an empty list.",
                        "items": {
                            "type": "object",
                            "properties": OFFER_FIELDS,
                            "required": list(OFFER_FIELDS),
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["id", "offers"],
                "additionalProperties": False,
            },
        },
        "ended": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The ids of saved offers that an email in this batch shows have ended or that "
                "the user has already taken, or an empty list. Leave out the saved offers you "
                "replace."
            ),
        },
    },
    "required": ["emails", "ended"],
    "additionalProperties": False,
}
