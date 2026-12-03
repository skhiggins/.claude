"""Build and (with --send) send one email from the Outlook desktop profile.

Part of the /send-email skill. Only run this after the user typed /send-email
in their own prompt; see SKILL.md. Without --send every subcommand is a dry
run: the item is built in memory, described, and discarded.

Subcommands
  forward  Plain forward of one existing message (found by EntryID).
  reply    Reply (or --all for reply-all) to one existing message.
  new      New message.
  verify   Read-only: show the Outbox count and the most recent Sent Items.

Examples
  python outlook_send.py forward --entryid ID --to ADDR
  python outlook_send.py forward --entryid ID --to ADDR --send
  python outlook_send.py new --to ADDR --subject "..." --body-file body.txt
  python outlook_send.py new --cc ADDR --bcc ADDR ADDR --subject "..."       --body-file body.txt --defer-until "2026-01-15 08:00"
  python outlook_send.py verify --last 3

Recipients: --to, --cc and --bcc (forward, new). To may be empty when there is
at least one Cc or Bcc recipient. --defer-until "YYYY-MM-DD HH:MM" (this
computer's local time) holds the message in the Outbox until that time; Outlook
must be running then for it to go out.

Text is never invented here: the body of a new message or reply, and the
optional note above a forward, come only from --body-file / --note-file.
Attachments are never added unless --attach is passed, and other emails
(.msg, .eml, ...) are refused as attachments.
"""
import argparse, html, os, sys
from datetime import datetime, timezone
import win32com.client

OL_TO, OL_CC, OL_BCC = 1, 2, 3
OL_DISCARD = 1
EMAIL_EXTS = (".msg", ".eml", ".oft", ".pst", ".ost", ".mbox")


def text_to_html(text):
    paras = [p for p in text.replace("\r\n", "\n").split("\n\n") if p.strip()]
    return "".join(
        "<p>{}</p>".format(html.escape(p).replace("\n", "<br>")) for p in paras)


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def add_recipients(item, to, cc, bcc=None):
    for addr in to or []:
        item.Recipients.Add(addr).Type = OL_TO
    for addr in cc or []:
        item.Recipients.Add(addr).Type = OL_CC
    for addr in bcc or []:
        item.Recipients.Add(addr).Type = OL_BCC
    return item.Recipients.ResolveAll()


def parse_defer(s):
    """'YYYY-MM-DD HH:MM' in this computer's local time; must be in the future."""
    if not s:
        return None
    try:
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M")
    except ValueError:
        sys.exit('--defer-until must look like "2026-01-15 08:00".')
    if dt <= datetime.now():
        sys.exit("NOT SENT: --defer-until ({}) is not in the future.".format(s))
    return dt


def describe(item, resolved, defer=None):
    print("SUBJECT:", item.Subject)
    for r in item.Recipients:
        kind = {OL_TO: "To", OL_CC: "Cc", OL_BCC: "Bcc"}.get(r.Type, "Other")
        print("  {}: {} (resolved: {})".format(kind, r.Name, r.Resolved))
    print("  all recipients resolved:", resolved)
    if defer is not None:
        print("  deferred delivery requested for: {} (local time)".format(defer.strftime("%Y-%m-%d %H:%M")))
        print("  deferred delivery as stored by Outlook:", str(item.DeferredDeliveryTime)[:16])
    else:
        print("  deferred delivery: none (sends immediately)")
    atts = [a.FileName or a.DisplayName for a in item.Attachments]
    print("  attachments ({}): {}".format(len(atts), atts))
    body = (item.Body or "").strip()
    print("  body, first 600 characters:")
    print("  | " + body[:600].replace("\r\n", "\n").replace("\n", "\n  | "))


def finish(item, resolved, send, defer=None):
    if defer is not None:
        # Outlook stores this property as local clock time. pywin32 shifts a naive
        # datetime to UTC when writing it, so label the local clock time as UTC to
        # stop the shift, then read the value back and compare.
        item.DeferredDeliveryTime = defer.replace(tzinfo=timezone.utc)
        stored = str(item.DeferredDeliveryTime)[:16]
        if stored != defer.strftime("%Y-%m-%d %H:%M"):
            describe(item, resolved, defer)
            item.Close(OL_DISCARD)
            sys.exit("NOT SENT: Outlook stored the delivery time as {}, not {}.".format(
                stored, defer.strftime("%Y-%m-%d %H:%M")))
    describe(item, resolved, defer)
    if item.Recipients.Count == 0:
        item.Close(OL_DISCARD)
        sys.exit("NOT SENT: the message has no recipients.")
    if not resolved:
        item.Close(OL_DISCARD)
        sys.exit("NOT SENT: at least one recipient did not resolve.")
    if send:
        item.Send()
        print("SENT" if defer is None else
              "SENT (held in the Outbox until {})".format(defer.strftime("%Y-%m-%d %H:%M")))
    else:
        item.Close(OL_DISCARD)
        print("DRY RUN: nothing was sent or saved.")


def add_attachments(item, paths):
    for p in paths or []:
        if p.lower().endswith(EMAIL_EXTS):
            sys.exit("Refused: other emails are never attached ({}).".format(p))
        if not os.path.isfile(p):
            sys.exit("Attachment not found: {}".format(p))
        item.Attachments.Add(os.path.abspath(p))


def get_item(ns, entryid, storeid):
    if storeid:
        return ns.GetItemFromID(entryid, storeid)
    return ns.GetItemFromID(entryid)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("forward")
    f.add_argument("--entryid", required=True)
    f.add_argument("--storeid", default=None)
    f.add_argument("--to", nargs="*", default=[])
    f.add_argument("--cc", nargs="*", default=[])
    f.add_argument("--bcc", nargs="*", default=[])
    f.add_argument("--defer-until", default=None, help='"YYYY-MM-DD HH:MM", local time')
    f.add_argument("--note-file", default=None,
                   help="text approved by the user, placed above the forwarded message")
    f.add_argument("--drop-attachments", action="store_true",
                   help="remove the original message's own attachments from the forward")
    f.add_argument("--send", action="store_true")

    r = sub.add_parser("reply")
    r.add_argument("--entryid", required=True)
    r.add_argument("--storeid", default=None)
    r.add_argument("--all", action="store_true", help="reply to all")
    r.add_argument("--body-file", required=True)
    r.add_argument("--attach", nargs="*", default=[],
                   help="files the user approved by name; never other emails")
    r.add_argument("--defer-until", default=None, help='"YYYY-MM-DD HH:MM", local time')
    r.add_argument("--send", action="store_true")

    n = sub.add_parser("new")
    n.add_argument("--to", nargs="*", default=[])
    n.add_argument("--cc", nargs="*", default=[])
    n.add_argument("--bcc", nargs="*", default=[])
    n.add_argument("--defer-until", default=None, help='"YYYY-MM-DD HH:MM", local time')
    n.add_argument("--subject", required=True)
    n.add_argument("--body-file", required=True)
    n.add_argument("--attach", nargs="*", default=[],
                   help="files the user approved by name; never other emails")
    n.add_argument("--send", action="store_true")

    v = sub.add_parser("verify")
    v.add_argument("--last", type=int, default=3)

    args = ap.parse_args()
    ol = win32com.client.Dispatch("Outlook.Application")
    ns = ol.GetNamespace("MAPI")

    if args.cmd == "verify":
        print("Outbox count:", ns.GetDefaultFolder(4).Items.Count)
        items = ns.GetDefaultFolder(5).Items
        items.Sort("[SentOn]", True)
        it, k = items.GetFirst(), 0
        while it is not None and k < args.last:
            try:
                atts = [a.FileName or a.DisplayName for a in it.Attachments]
                print("  {} | {} | to: {} | attachments: {}".format(
                    str(it.SentOn)[:19], it.Subject, it.To, atts))
            except Exception as e:
                print("  (unreadable item: {})".format(e))
            it, k = items.GetNext(), k + 1
        return

    defer = parse_defer(args.defer_until)

    if args.cmd == "forward":
        src = get_item(ns, args.entryid, args.storeid)
        item = src.Forward()
        if args.drop_attachments:
            while item.Attachments.Count:
                item.Attachments.Remove(1)
        if args.note_file:
            item.HTMLBody = text_to_html(read_text(args.note_file)) + item.HTMLBody
        resolved = add_recipients(item, args.to, args.cc, args.bcc)
    elif args.cmd == "reply":
        src = get_item(ns, args.entryid, args.storeid)
        item = src.ReplyAll() if args.all else src.Reply()
        item.HTMLBody = text_to_html(read_text(args.body_file)) + item.HTMLBody
        add_attachments(item, args.attach)
        resolved = item.Recipients.ResolveAll()
    else:  # new
        item = ol.CreateItem(0)
        item.Subject = args.subject
        item.Body = read_text(args.body_file)
        add_attachments(item, args.attach)
        resolved = add_recipients(item, args.to, args.cc, args.bcc)

    finish(item, resolved, args.send, defer)


if __name__ == "__main__":
    main()
