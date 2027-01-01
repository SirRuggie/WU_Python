import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import LoadError from "../LoadError";
import EmptyState from "../EmptyState";
import FilterChips from "../FilterChips";
import { Button, Input } from "../rosterUi/primitives";
import CardGrid from "./CardGrid";
import { MemberLine } from "./TradeList";
import {
  CARDS_API,
  type CardGroup,
  type Collection,
  groupValue,
  type EveryonePage,
} from "./types";

export default function CardDirectory({
  groups,
  onDenied,
  active = true,
  refreshKey = 0,
}: {
  groups: CardGroup[];
  active?: boolean;
  refreshKey?: number;
  onDenied: (cause: unknown) => void;
}) {
  const [search, setSearch] = useState("");
  const [card, setCard] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<EveryonePage>();
  const [member, setMember] = useState<Collection>();
  const [groupId, setGroupId] = useState(groups[0]?.id || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [nonce, setNonce] = useState(0);
  const sequence = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const toolbar = useRef<HTMLDivElement>(null);
  const originTag = useRef("");
  const memberOpen = useRef(false);
  const [restoreFocus, setRestoreFocus] = useState(false);
  const memberRows = useRef(new Map<string, HTMLLIElement>());
  useEffect(() => {
    if (!active) return;
    const current = ++sequence.current;
    const controller = new AbortController();
    setBusy(true);
    if (!memberOpen.current) setPage(undefined);
    setError("");
    const timeout = setTimeout(
      () => {
        const query = new URLSearchParams({
          search,
          card,
          offset: String(offset),
          limit: "25",
        });
        const detail = memberOpen.current;
        const requests: Promise<void>[] = [
          api<EveryonePage>(
            `${CARDS_API}/everyone?${query}`,
            "GET",
            undefined,
            {
              signal: controller.signal,
            },
          ).then((result) => {
            if (current === sequence.current) setPage(result);
          }),
        ];
        if (detail) {
          requests.push(
            api<{ collection: Collection }>(
              `${CARDS_API}/everyone/${encodeURIComponent(originTag.current)}`,
              "GET",
              undefined,
              { signal: controller.signal },
            ).then((result) => {
              if (current === sequence.current && memberOpen.current)
                setMember(result.collection);
            }),
          );
        }
        void Promise.allSettled(requests).then((results) => {
          if (current !== sequence.current || controller.signal.aborted) return;
          const failures = results.filter(
            (result): result is PromiseRejectedResult =>
              result.status === "rejected",
          );
          for (const failure of failures) onDenied(failure.reason);
          setError(
            failures
              .map(({ reason }) =>
                reason instanceof Error
                  ? reason.message
                  : "Could not refresh cards and members.",
              )
              .join(" "),
          );
          setBusy(false);
        });
      },
      search ? 250 : 0,
    );
    return () => {
      controller.abort();
      clearTimeout(timeout);
      sequence.current += 1;
    };
  }, [search, card, offset, nonce, onDenied, active, refreshKey]);
  async function open(row: Collection) {
    if (busy) return;
    const current = ++sequence.current;
    originTag.current = row.tag;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ collection: Collection }>(
        `${CARDS_API}/everyone/${encodeURIComponent(row.tag)}`,
      );
      if (current === sequence.current) {
        window.history.pushState(
          { ...window.history.state, cardMember: row.tag },
          "",
          window.location.href,
        );
        setMember(result.collection);
        memberOpen.current = true;
        requestAnimationFrame(() => heading.current?.focus());
      }
    } catch (cause) {
      if (current === sequence.current) {
        onDenied(cause);
        setError(
          cause instanceof Error ? cause.message : "Could not load cards.",
        );
      }
    } finally {
      if (current === sequence.current) setBusy(false);
    }
  }
  useEffect(() => {
    const back = () => {
      if (!window.history.state?.cardMember) {
        sequence.current += 1;
        setNonce((value) => value + 1);
        setBusy(false);
        setMember(undefined);
        setPage(undefined);
        if (memberOpen.current) setRestoreFocus(true);
        memberOpen.current = false;
      }
    };
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);
  useEffect(() => {
    if (!restoreFocus || member || busy || (!page && !error)) return;
    const frame = requestAnimationFrame(() => {
      const target =
        memberRows.current.get(originTag.current)?.querySelector("button") ||
        heading.current;
      if (target?.isConnected && !target.closest("[hidden]")) target.focus();
      setRestoreFocus(false);
    });
    return () => cancelAnimationFrame(frame);
  }, [restoreFocus, member, busy, page, error]);
  const group = groups.find((row) => row.id === groupId) || groups[0];
  if (member && group)
    return (
      <section className="card-event-directory-grid">
        <Button
          onClick={() => {
            window.history.back();
            sequence.current += 1;
            setBusy(false);
            setMember(undefined);
            setPage(undefined);
            setRestoreFocus(true);
            memberOpen.current = false;
            setNonce((value) => value + 1);
          }}
        >
          Back to everyone
        </Button>
        <h2 ref={heading} tabIndex={-1}>
          {member.player_name || "Member"}’s cards
        </h2>
        <p>{member.clan_name || "Clan unavailable"}</p>
        {busy && <p role="status">Refreshing cards…</p>}
        {error && (
          <LoadError
            message={error}
            onRetry={() => setNonce((value) => value + 1)}
          />
        )}
        <FilterChips
          label="Card group"
          options={groups.map((row) => ({ value: row.id, label: row.name }))}
          value={group.id}
          onChange={setGroupId}
        />
        {!member.groups[group.id] && <p>Not entered yet</p>}
        {member.groups[group.id] && (
          <CardGrid
            group={group}
            collection={groupValue(group, member)}
            known
          />
        )}
      </section>
    );
  return (
    <section>
      <h2 ref={heading} tabIndex={-1}>
        Everyone
      </h2>
      <div className="card-event-toolbar" ref={toolbar}>
        <Input
          className="card-event-search"
          type="search"
          label="Search members or cards"
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
            setOffset(0);
          }}
          onClear={() => {
            setSearch("");
            setOffset(0);
          }}
        />
      </div>
      {card && (
        <div
          className="card-event-selected-filter"
          role="group"
          aria-label="Selected card filter"
        >
          <span>
            Card:{" "}
            {groups
              .flatMap((group) => group.cards)
              .find((item) => item.id === card)?.name || card}
          </span>
          <Button
            aria-label="Clear card filter"
            onClick={() => {
              setCard("");
              setOffset(0);
              toolbar.current?.querySelector("input")?.focus();
            }}
          >
            Clear
          </Button>
        </div>
      )}
      {busy && <p role="status">Loading members…</p>}
      {error && (
        <LoadError
          message={error}
          onRetry={() => setNonce((value) => value + 1)}
        />
      )}
      {page && !page.accounts.length && !page.card_results?.length && (
        <EmptyState
          title={search || card ? "No matching members" : "No cards shared yet"}
          line={
            search || card
              ? "Try another member or card."
              : "Members appear here after they enter cards and turn on Show my cards."
          }
        />
      )}
      {!!page?.card_results?.length && (
        <section>
          <h3>Cards</h3>
          <ul className="card-event-members">
            {page.card_results.map((result) => (
              <li key={result.card.id} className="card">
                <Button
                  onClick={() => {
                    setCard(result.card.id);
                    setSearch("");
                    setOffset(0);
                  }}
                >
                  {result.card.name}
                </Button>
                <p>
                  {result.have_spare} with a spare · {result.need} need this
                  card
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}
      {!!page?.accounts.length && <h3>Members</h3>}
      <ul className="card-event-members">
        {page?.accounts.map((row) => (
          <li
            className="card"
            key={row.tag}
            ref={(node) => {
              if (node) memberRows.current.set(row.tag, node);
              else memberRows.current.delete(row.tag);
            }}
          >
            <MemberLine row={row} onOpen={() => void open(row)} />
            {card && (
              <p>
                {Object.values(row.groups).some((group) =>
                  group.spare.includes(card),
                )
                  ? "Has a spare"
                  : Object.values(row.groups).some((group) =>
                        group.missing.includes(card),
                      )
                    ? "Needs this card"
                    : "Has one"}
              </p>
            )}
          </li>
        ))}
      </ul>
      {page && (offset > 0 || page.has_more) && (
        <div className="card-event-paging">
          <Button
            disabled={busy || offset === 0}
            onClick={() => setOffset((value) => Math.max(0, value - 25))}
          >
            Previous members
          </Button>
          <Button
            disabled={busy || !page.has_more}
            onClick={() => setOffset((value) => value + 25)}
          >
            Next members
          </Button>
        </div>
      )}
    </section>
  );
}
