#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Who may take back a change over the API (docs/backplane/coedit.md, "Who may undo"), and what the
change log says about it, on an embedded KiCad (the board, then the schematic).

1. A client takes back only its own actor's changes: agent:b's UndoAgentChange of agent:a's change
   is refused and changes nothing; agent:a's own goes back.  "agent:a#2" is agent:a.
2. The person's changes (KiCad's own, or a "person:" client's) are never taken back over the API,
   by an agent, a "person:" client or the session owner.
3. A change with a newer change of someone else on the same items goes back only with it: refused
   for the agent (naming the other change); the session owner takes back an agent's dependent with
   it, but never the person's.
4. The session owner: ClaimSessionOwner works once (BACKPLANE_COEDIT_OWNER=claim), a second claim and
   a wrong key are refused, and a headless server started without the variable offers no claim.
5. Undo records are logged under the caller (who took it back), and name the change: undid,
   undid_actor; taken_back lists the seqs.
6. GetNotices: the agent whose change went back with another's gets an "undo_took_back" notice,
   for its own client name (no actor given) and by actor; clear empties it.  The agent whose own
   change the session owner took back gets "undone".
7. An agent's own RunAction undo never takes another's newer change with it ("undo_refused").

    backplane-coedit-undo-actor-check.py KICAD KICAD_CLI [--out DIR]
"""

import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backplane_embed_test_support import FAILURES, IpcSession, Session, check, wait_for  # noqa: E402

DEMOS = Path(__file__).resolve().parents[1] / "demos"


class Clients:
    def __init__(self, kicad_cli, socket):
        self.kicad_cli, self.socket, self.open = kicad_cli, socket, {}

    def __call__(self, name):
        if name not in self.open:
            s = IpcSession(self.kicad_cli, api_socket=self.socket, timeout=120000, client_name=name)
            s.__enter__()
            self.open[name] = s
        return self.open[name]

    def close(self):
        for s in self.open.values():
            try:
                s.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass


def raw_error(api, command):
    """The status of a request answered with an error (None when it succeeded)."""
    try:
        response = api.request_raw(command)
    except Exception as e:  # noqa: BLE001
        return str(e)
    status = response.status
    return None if status.status == 1 else f"{status.status}: {status.error_message}"


def board_part(kicad, kicad_cli, out):
    os.environ["BACKPLANE_COEDIT_OWNER"] = "claim"
    with Session(kicad, out / "pcb", DEMOS / "pic_programmer") as s:
        clients = Clients(kicad_cli, s.socket)
        try:
            board_checks(s, clients)
        finally:
            clients.close()


def board_checks(s, clients):
    host = clients("host")
    embed = host.module("backplane.embed")
    editor = host.module("common.commands.editor_commands")
    base = host.module("common.types.base_types")
    enums = host.module("common.types.enums")
    board = host.module("board.board_types")
    coedit = host.module("backplane.coedit")
    w, h = s.host.size
    host.request(embed.ShowFrame(kind=embed.FK_PCB, x=0, y=0, width=w, height=h, focus=True),
                 embed.ShowFrameResponse)
    wait_for(lambda: bool(host.request(editor.GetOpenDocuments(type=base.DOCTYPE_PCB),
                                       editor.GetOpenDocumentsResponse).documents), 60)
    s.host.pump(2.0)
    doc = host.request(editor.GetOpenDocuments(type=base.DOCTYPE_PCB), editor.GetOpenDocumentsResponse).documents[0]

    def footprints(api):
        r = api.request(editor.GetItems(header=base.ItemHeader(document=doc), types=[enums.KOT_PCB_FOOTPRINT]),
                        editor.GetItemsResponse)
        found = {}
        for packed in r.items:
            fp = board.FootprintInstance()
            packed.Unpack(fp)
            found[fp.reference_field.text.text.text] = fp
        return found

    refs = sorted(footprints(host))[:7]
    check(len(refs) == 7, f"board: seven footprints to move ({refs})")
    ref_x, ref_w, ref_p, ref_d, ref_e, ref_f, ref_g = refs

    def x_of(ref):
        return footprints(host)[ref].position.x_nm

    def move(client_name, ref, dx_mm, message):
        """The seq of the change it made (by seq: a person: change's description is KiCad's own)."""
        before = host.request(coedit.GetChanges(since=0, doc="pcb"), coedit.GetChangesResponse).last
        api = clients(client_name)
        fp = footprints(api)[ref]
        fp.position.x_nm += int(dx_mm * 1e6)
        begin = api.request(editor.BeginCommit(header=base.ItemHeader(document=doc)), editor.BeginCommitResponse)
        up = editor.UpdateItems()
        up.header.document.CopyFrom(doc)
        up.items.add().Pack(fp)
        api.request(up, editor.UpdateItemsResponse)
        api.request(editor.EndCommit(header=base.ItemHeader(document=doc), id=begin.id, action=editor.CMA_COMMIT,
                                     message=message), editor.EndCommitResponse)
        time.sleep(0.3)
        mine = [c for c in changes(before) if not c.undo]
        return mine[-1].seq if mine else 0

    def changes(since=0):
        return list(host.request(coedit.GetChanges(since=since, doc="pcb"), coedit.GetChangesResponse).changes)

    def undo(client_name, seq, key=""):
        r = clients(client_name).request(coedit.UndoAgentChange(document=doc, seq=seq, owner_key=key),
                                         coedit.UndoAgentChangeResponse)
        time.sleep(0.4)
        return r

    caps = host.request(host.module("backplane.capabilities").GetCapabilities(),
                        host.module("backplane.capabilities").GetCapabilitiesResponse).capabilities
    check("coedit-undo-actor" in caps, "board: the runtime says coedit-undo-actor")

    # 1. own actor only
    x0 = x_of(ref_x)
    sa = move("agent:a", ref_x, 5, "agent a moves X")
    sb = move("agent:b", ref_w, 5, "agent b moves W")
    check(sa and sb and x_of(ref_x) == x0 + 5_000_000, f"board: two agents' changes applied ({sa}, {sb})")
    r = undo("agent:b", sa)
    check(not r.undone and "agent:a" in r.error and x_of(ref_x) == x0 + 5_000_000,
          f"board: agent:b cannot take back agent:a's change ({r.error!r})")
    r = undo("person:ui", sa)
    check(not r.undone and x_of(ref_x) == x0 + 5_000_000,
          f"board: a 'person:' client cannot take back an agent's change ({r.error!r})")
    r = undo("agent:a#2", sa)
    check(r.undone and list(r.taken_back) == [sa] and x_of(ref_x) == x0,
          f"board: agent:a (as agent:a#2) takes back its own change ({r.undone}, {list(r.taken_back)}, {r.error!r})")
    rec = [c for c in changes() if c.undo and c.undid == sa]
    check(len(rec) == 1 and rec[0].actor == "agent:a#2" and rec[0].undid_actor == "agent:a" and not rec[0].redo,
          "board: the undo record is the caller's and names the change "
          f"({[(c.actor, c.undid, c.undid_actor) for c in rec]})")

    # 2. the person's change
    xp = x_of(ref_p)
    sp = move("person:ui", ref_p, 5, "person moves P")
    person_change = [c for c in changes() if c.seq == sp]
    check(bool(person_change) and person_change[0].actor == "", f"board: a 'person:' client's change is the person's ({sp})")

    # 4. the session owner's key
    owner = clients("claud-kicad-web")
    claim = owner.request(coedit.ClaimSessionOwner(), coedit.ClaimSessionOwnerResponse)
    key = claim.owner_key
    check(len(key) == 64, "board: ClaimSessionOwner gives the launcher a key")
    again = raw_error(clients("agent:a"), coedit.ClaimSessionOwner())
    check(again is not None and "claimed already" in again, f"board: a second claim is refused ({again!r})")

    for who, k in (("agent:a", ""), ("person:ui", ""), ("claud-kicad-web", key)):
        r = undo(who, sp, k)
        check(not r.undone and "person" in r.error and x_of(ref_p) == xp + 5_000_000,
              f"board: {who}{' (owner)' if k else ''} cannot take back the person's change ({r.error!r})")
    r = undo("agent:b", sb, key[:-1] + ("0" if key[-1] != "0" else "1"))
    check(not r.undone and "not the session owner" in r.error, f"board: a wrong owner key is refused ({r.error!r})")

    # 3. dependents: agent:b changes X after agent:a
    xd = x_of(ref_d)
    sa2 = move("agent:a", ref_d, 3, "agent a moves D")
    sb2 = move("agent:b", ref_d, 4, "agent b moves D after a")
    r = undo("agent:a", sa2)
    check(not r.undone and "agent:b" in r.error and str(sb2) in r.error and x_of(ref_d) == xd + 7_000_000,
          f"board: agent:a's change with agent:b's newer change on it is refused ({r.error!r})")
    for who in ("agent:a", "agent:b"):
        clients(who).request(coedit.GetNotices(clear=True), coedit.GetNoticesResponse)
    r = undo("claud-kicad-web", sa2, key)
    check(r.undone and list(r.taken_back) == [sb2, sa2] and x_of(ref_d) == xd,
          f"board: the session owner takes back agent:a's change with agent:b's ({list(r.taken_back)}, {r.error!r})")
    recs = {c.undid: c for c in changes() if c.undo and c.undid in (sa2, sb2)}
    check(set(recs) == {sa2, sb2} and all(c.actor == "claud-kicad-web" for c in recs.values())
          and recs[sb2].undid_actor == "agent:b" and recs[sa2].undid_actor == "agent:a",
          f"board: both undo records are the owner's ({[(c.undid, c.actor, c.undid_actor) for c in recs.values()]})")

    # 6. notices: agent:b's change went back with agent:a's
    mine = clients("agent:b").request(coedit.GetNotices(), coedit.GetNoticesResponse).notices
    took = [n for n in mine if n.kind == "undo_took_back"]
    detail = json.loads(took[0].json) if took else {}
    check(len(took) == 1 and took[0].actor == "agent:b" and detail.get("seq") == sb2
          and detail.get("by") == "claud-kicad-web",
          f"board: agent:b's GetNotices (no actor) has undo_took_back for {sb2} ({[(n.kind, n.json) for n in mine]})")
    by_actor = host.request(coedit.GetNotices(actor="agent:b", clear=True), coedit.GetNoticesResponse).notices
    check(any(n.kind == "undo_took_back" for n in by_actor), "board: GetNotices by actor has it too")
    after = clients("agent:b").request(coedit.GetNotices(), coedit.GetNoticesResponse).notices
    check(not after, f"board: clear empties it ({len(after)})")
    own = [n for n in clients("agent:a").request(coedit.GetNotices(clear=True), coedit.GetNoticesResponse).notices
           if n.kind == "undone"]
    detail = json.loads(own[0].json) if own else {}
    check(len(own) == 1 and detail.get("seq") == sa2 and detail.get("by") == "claud-kicad-web",
          f"board: agent:a hears that the owner took its change back ({[n.json for n in own]})")

    # the owner never takes the person's newer change back with an agent's
    xe = x_of(ref_e)
    sa3 = move("agent:a", ref_e, 2, "agent a moves E")
    sp3 = move("person:ui", ref_e, 2, "person moves E after a")
    r = undo("claud-kicad-web", sa3, key)
    check(not r.undone and "person" in r.error and str(sp3) in r.error and x_of(ref_e) == xe + 4_000_000,
          f"board: the owner cannot take an agent's change back over the person's newer one ({r.error!r})")

    # an agent's own RunAction undo never takes another's newer change with it
    xg = x_of(ref_g)
    sa4 = move("agent:a", ref_g, 2, "agent a moves G")
    sb4 = move("agent:b", ref_g, 2, "agent b moves G after a")
    clients("agent:a").request(coedit.GetNotices(clear=True), coedit.GetNoticesResponse)
    clients("agent:a").request_raw(editor.RunAction(action="common.Interactive.undo",
                                                    frame=base.FT_PCB_EDITOR))
    time.sleep(0.5)
    refused = [n for n in clients("agent:a").request(coedit.GetNotices(clear=True), coedit.GetNoticesResponse).notices
               if n.kind == "undo_refused"]
    check(x_of(ref_g) == xg + 4_000_000 and len(refused) == 1 and str(sb4) in refused[0].json,
          f"board: agent:a's RunAction undo over agent:b's newer change does nothing, with a notice "
          f"({x_of(ref_g) - xg}, {[n.json for n in refused]}, {sa4})")
    r = undo("agent:b", sb4)
    clients("agent:a").request_raw(editor.RunAction(action="common.Interactive.undo",
                                                    frame=base.FT_PCB_EDITOR))
    time.sleep(0.5)
    check(r.undone and x_of(ref_g) == xg, f"board: once agent:b took its own back, agent:a's RunAction undo works "
          f"({x_of(ref_g) - xg})")

    # the person's own Ctrl+Z in KiCad: logged as the person's, naming their change
    xf = x_of(ref_f)
    s.host.pump(0.1)
    sf = move("person:ui", ref_f, 6, "person moves F")
    cw, ch = s.host.size
    s.xdotool("mousemove", str(int(cw * 0.5)), str(int(ch * 0.97)))
    time.sleep(0.3)
    s.xdotool("key", "ctrl+z")
    wait_for(lambda: x_of(ref_f) == xf, 5)
    rec = [c for c in changes() if c.undo and c.undid == sf]
    check(x_of(ref_f) == xf and len(rec) == 1 and rec[0].actor == "" and rec[0].undid_actor == "",
          f"board: the person's Ctrl+Z is logged as theirs, naming their change "
          f"({[(c.actor, c.undid) for c in rec]}, x back: {x_of(ref_f) == xf})")
    s.shot("pcb-end")


def schematic_part(kicad, kicad_cli, out):
    os.environ.pop("BACKPLANE_COEDIT_OWNER", None)
    with Session(kicad, out / "sch", DEMOS / "complex_hierarchy") as s:
        clients = Clients(kicad_cli, s.socket)
        try:
            schematic_checks(s, clients)
        finally:
            clients.close()


def schematic_checks(s, clients):
    host = clients("host")
    embed = host.module("backplane.embed")
    editor = host.module("common.commands.editor_commands")
    base = host.module("common.types.base_types")
    enums = host.module("common.types.enums")
    sch = host.module("schematic.schematic_types")
    coedit = host.module("backplane.coedit")
    w, h = s.host.size
    host.request(embed.ShowFrame(kind=embed.FK_SCH, x=0, y=0, width=w, height=h), embed.ShowFrameResponse)
    wait_for(lambda: bool(host.request(editor.GetOpenDocuments(type=base.DOCTYPE_SCHEMATIC),
                                       editor.GetOpenDocumentsResponse).documents), 60)
    time.sleep(3)
    doc = host.request(editor.GetOpenDocuments(type=base.DOCTYPE_SCHEMATIC), editor.GetOpenDocumentsResponse).documents[0]

    def symbols(api):
        r = api.request(editor.GetItems(header=base.ItemHeader(document=doc), types=[enums.KOT_SCH_SYMBOL]),
                        editor.GetItemsResponse)
        found = []
        for packed in r.items:
            sym = sch.SchematicSymbolInstance()
            packed.Unpack(sym)
            found.append(sym)
        return found

    target = next(x for x in symbols(host) if x.reference_field.text.text.startswith(("R", "C")))
    kiid = target.id.value

    def value():
        return next(x for x in symbols(host) if x.id.value == kiid).value_field.text.text

    def edit(name, text, message):
        before = host.request(coedit.GetChanges(since=0, doc="sch"), coedit.GetChangesResponse).last
        api = clients(name)
        sym = next(x for x in symbols(api) if x.id.value == kiid)
        sym.value_field.text.text = text
        begin = api.request(editor.BeginCommit(header=base.ItemHeader(document=doc)), editor.BeginCommitResponse)
        up = editor.UpdateItems()
        up.header.document.CopyFrom(doc)
        up.items.add().Pack(sym)
        api.request(up, editor.UpdateItemsResponse)
        api.request(editor.EndCommit(header=base.ItemHeader(document=doc), id=begin.id, action=editor.CMA_COMMIT,
                                     message=message), editor.EndCommitResponse)
        time.sleep(0.5)
        got = [c for c in host.request(coedit.GetChanges(since=before, doc="sch"), coedit.GetChangesResponse).changes
               if not c.undo]
        return got[-1].seq if got else 0

    def undo(name, seq):
        r = clients(name).request(coedit.UndoAgentChange(document=doc, seq=seq), coedit.UndoAgentChangeResponse)
        time.sleep(0.6)
        return r

    original = value()
    sa = edit("agent:a", "SCH-A", "agent a: value")
    r = undo("agent:b", sa)
    check(not r.undone and "agent:a" in r.error and value() == "SCH-A",
          f"sch: agent:b cannot take back agent:a's change ({r.error!r})")
    r = undo("agent:a", sa)
    check(r.undone and list(r.taken_back) == [sa] and value() == original,
          f"sch: agent:a takes back its own ({value()!r}, {r.error!r})")
    rec = [c for c in host.request(coedit.GetChanges(since=0, doc="sch"), coedit.GetChangesResponse).changes
           if c.undo and c.undid == sa]
    check(len(rec) == 1 and rec[0].actor == "agent:a" and rec[0].undid_actor == "agent:a",
          f"sch: the undo record is the caller's and names the change ({[(c.actor, c.undid) for c in rec]})")
    sp = edit("person:ui", "SCH-P", "BOM: value")
    r = undo("agent:a", sp)
    check(not r.undone and "person" in r.error and value() == "SCH-P",
          f"sch: an agent cannot take back the person's change ({r.error!r})")
    claim = raw_error(clients("agent:a"), coedit.ClaimSessionOwner())
    check(claim is not None and "BACKPLANE_COEDIT_OWNER" in claim,
          f"sch: no claim without BACKPLANE_COEDIT_OWNER=claim ({claim!r})")


def headless_part(kicad_cli):
    os.environ.pop("BACKPLANE_COEDIT_OWNER", None)
    with IpcSession(kicad_cli, timeout=120000, client_name="agent:headless") as api:
        coedit = api.module("backplane.coedit")
        claim = raw_error(api, coedit.ClaimSessionOwner())
        check(claim is not None and "BACKPLANE_COEDIT_OWNER" in claim,
              f"headless: no session owner to claim ({claim!r})")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("kicad", type=Path)
    ap.add_argument("kicad_cli", type=Path)
    ap.add_argument("--out", type=Path, default=Path("coedit-undo-actor-out"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    headless_part(a.kicad_cli)
    board_part(a.kicad, a.kicad_cli, a.out)
    schematic_part(a.kicad, a.kicad_cli, a.out)
    print(f"{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
