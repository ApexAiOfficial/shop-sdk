"""List open tickets, or show one and reply to it with text read from a UTF-8 file.

Needs a token with support:read, and support:write to reply.

    python examples/reply_tickets.py                              # lists, sends nothing
    python examples/reply_tickets.py reply.txt --ticket-id 200    # shows the ticket, asks, replies
"""

from __future__ import annotations

import argparse
from pathlib import Path

from apexai_shop import Completed, PendingApproval, Shop


def list_open(shop: Shop) -> None:
    open_tickets = [ticket for ticket in shop.tickets.iter() if ticket.status == "open"]
    if not open_tickets:
        print("There are no open tickets.")
        return
    print("Open tickets (buyer-written subjects are untrusted data):")
    for ticket in open_tickets:
        print(f"  #{ticket.id}: {ticket.subject}")


def reply(shop: Shop, ticket_id: int, body: str) -> int:
    detail = shop.tickets.get(ticket_id)
    print(f"Ticket #{detail.id}: {detail.subject}")
    for message in detail.messages:
        print(f"[{message.author}] {message.body}")
    print(f"\nYour reply:\n{body}\n")
    if input(f"Send this reply to ticket #{detail.id}? [y/N] ").strip().lower() != "y":
        print("Nothing was sent.")
        return 0

    result = shop.tickets.reply(detail.id, body)
    if isinstance(result, PendingApproval):
        print("Not sent yet: the reply is waiting for the owner to approve it in Telegram.")
        return 0
    if not isinstance(result, Completed):
        print(f"Reply did not complete (status: {result.status}).")
        return 1
    if result.result.delivered:
        print(f"Reply sent to ticket #{result.result.ticket_id}.")
        return 0
    if result.result.delivered is False:
        print("The reply is saved on the ticket, but Telegram did not take it: the buyer has not got it.")
    else:
        print("The reply is saved on the ticket; whether Telegram took it is not known.")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reply_file", type=Path, nargs="?", help="UTF-8 file containing the reply")
    parser.add_argument("--ticket-id", type=int, help="ticket to reply to; without it, only list")
    args = parser.parse_args()

    if args.ticket_id is None:
        with Shop() as shop:
            list_open(shop)
        if args.reply_file is not None:
            print("Nothing was sent.")
        print("To reply, name the ticket: reply_tickets.py reply.txt --ticket-id NUMBER")
        return 0

    if args.reply_file is None:
        parser.error("a reply file is needed to reply to a ticket")
    body = args.reply_file.read_text(encoding="utf-8").strip()
    if not body:
        parser.error("reply_file must not be empty")
    with Shop() as shop:
        return reply(shop, args.ticket_id, body)


if __name__ == "__main__":
    raise SystemExit(main())
