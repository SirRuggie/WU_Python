import ListToolbar from "./rosterUi/ListToolbar";
import { formatNumber } from "./format";
import { countLabel } from "./countLabel";
import { searchInputProps } from "./inputProps";
import type { ReactNode } from "react";
import RefreshControl, {
  RefreshButton,
  useRefreshTime,
} from "./RefreshControl";
import LoadError from "./LoadError";
import useConfirmDialog from "./useConfirmDialog";
import {
  registerActionPanel,
  isTopActionPanel,
  panelHistoryState,
  installPanelBackHandler,
  backOutOfPanelEntry,
} from "./actionPanelHistory";
import { useEffect, useRef, useState } from "react";
import { api, apiUpload, ApiError } from "./api";
import { imageCategory, defaultImageCategories } from "./imageCategories";
import "./ImageGallery.css";
export type ImageItem = {
  url: string;
  name: string;
  commands: string[];
  stored: boolean;
  archived: boolean;
  folder?: string;
};
const expected = (item: ImageItem) => ({
  name: item.name,
  folder: item.folder || "",
  archived: item.archived,
});

let imageConfirmationSerial = 0;
function useImageConfirmation() {
  const [decision, setDecision] = useState(0);
  const pending = useRef(false);
  const { confirm, dialog } = useConfirmDialog(String(decision));
  async function ask(text: string, label = "Discard changes") {
    if (pending.current) return false;
    pending.current = true;
    const marker = `image-confirm-${++imageConfirmationSerial}`;
    const unregister = registerActionPanel(marker);
    const state = panelHistoryState(window.history.state, marker);
    let consumed = false;
    window.history.pushState(state, "", window.location.href);
    const uninstall = installPanelBackHandler({
      windowPort: window,
      historyPort: window.history,
      marker,
      panelState: state,
      isBusy: () => false,
      isTop: () => isTopActionPanel(marker),
      close: () => {
        consumed = true;
        setDecision((value) => value + 1);
      },
    });
    try {
      return await confirm(text, label);
    } finally {
      uninstall();
      unregister();
      if (!consumed)
        backOutOfPanelEntry({
          windowPort: window,
          historyPort: window.history,
          marker,
        });
      pending.current = false;
    }
  }
  return { ask, dialog };
}

export default function ImageCollection({
  onChoose,
  onDirty,
  onGuard,
  pageHeader,
}: {
  pageHeader?: (control: ReactNode) => ReactNode;
  onChoose?: (url: string) => void;
  onDirty?: (value: boolean) => void;
  onGuard?: (guard: () => Promise<boolean>) => void;
}) {
  const [images, setImages] = useState<ImageItem[]>([]),
    [query, setQuery] = useState(""),
    [filter, setFilter] = useState("active"),
    [folder, setFolder] = useState("*"),
    [page, setPage] = useState(0);
  const [loading, setLoading] = useState(true),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [editing, setEditing] = useState<ImageItem | null>(null),
    [name, setName] = useState(""),
    [category, setCategory] = useState("");
  const [adding, setAdding] = useState(false),
    [link, setLink] = useState(""),
    [files, setFiles] = useState<File[]>([]),
    [uploadCategory, setUploadCategory] = useState("");
  const [selected, setSelected] = useState<string[]>([]),
    [destination, setDestination] = useState(""),
    [copied, setCopied] = useState("");
  const [failed, setFailed] = useState<string[]>([]);
  // Only a failed gallery load offers Try again; action errors do not.
  const [loadFailed, setLoadFailed] = useState(false);
  const alive = useRef(true),
    operation = useRef(false),
    sequence = useRef(0);
  const dirty =
    !!(
      editing &&
      (name !== editing.name || category !== imageCategory(editing.folder))
    ) ||
    !!link.trim() ||
    files.length > 0;
  const { ask, dialog } = useImageConfirmation();
  const guarding = useRef(false);
  const guard = async () => {
    if (operation.current || guarding.current) return false;
    guarding.current = true;
    const turn = sequence.current;
    try {
      const allowed =
        !dirty ||
        (await ask("Discard unsaved image details or pending uploads?"));
      return (
        allowed &&
        alive.current &&
        !operation.current &&
        turn === sequence.current
      );
    } finally {
      guarding.current = false;
    }
  };
  useEffect(() => {
    onDirty?.(dirty || busy);
    onGuard?.(guard);
    const protect = (e: BeforeUnloadEvent) => {
      if (dirty || busy) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", protect);
    return () => {
      onDirty?.(false);
      window.removeEventListener("beforeunload", protect);
    };
  }, [dirty, busy, onDirty, onGuard]);
  function failure(e: unknown, fallback: string) {
    if (e instanceof ApiError && [401, 403].includes(e.status)) {
      setImages([]);
      setSelected([]);
      setEditing(null);
      setFiles([]);
      setLink("");
    }
    setError(e instanceof Error ? e.message : fallback);
  }
  async function load() {
    const turn = ++sequence.current;
    setLoading(true);
    try {
      const result = await api<{ images: ImageItem[] }>(
        "/manage/text-command-images",
      );
      if (alive.current && turn === sequence.current) {
        setImages(result.images);
        setFailed([]);
        setLoadFailed(false);
      }
    } catch (e) {
      if (alive.current && turn === sequence.current) {
        failure(e, "Could not load images.");
        setLoadFailed(true);
      }
    } finally {
      if (alive.current && turn === sequence.current) setLoading(false);
    }
  }
  useEffect(() => {
    alive.current = true;
    void load();
    return () => {
      alive.current = false;
      sequence.current++;
    };
  }, []);
  useEffect(() => setPage(0), [query, filter, folder]);
  async function run(action: () => Promise<void>) {
    if (operation.current) return;
    operation.current = true;
    sequence.current++;
    setLoading(false);
    setBusy(true);
    setError("");
    setLoadFailed(false);
    setNotice("");
    try {
      await action();
    } catch (e) {
      if (alive.current)
        failure(
          e,
          "The change could not be confirmed. Refresh the gallery before trying again.",
        );
    } finally {
      operation.current = false;
      if (alive.current) setBusy(false);
    }
  }
  async function update(item: ImageItem, changes: Partial<ImageItem>) {
    return api<ImageItem>("/manage/text-command-images", "PATCH", {
      url: item.url,
      ...expected(item),
      ...changes,
      expected: expected(item),
    });
  }
  async function saveDetails(item: ImageItem) {
    await run(async () => {
      const result = await update(item, {
        name: name.trim(),
        folder:
          category === imageCategory(item.folder)
            ? item.folder || ""
            : category.trim(),
      });
      setImages((rows) =>
        rows.map((row) => (row.url === item.url ? result : row)),
      );
      setEditing(null);
      setNotice("Image details saved. Links stay the same.");
    });
  }
  async function archive(item: ImageItem) {
    if (!(await guard())) return;
    await run(async () => {
      const result = await update(item, { archived: !item.archived });
      setImages((rows) =>
        rows.map((row) => (row.url === item.url ? result : row)),
      );
      setSelected((rows) => rows.filter((url) => url !== item.url));
      setEditing(null);
      setNotice(
        result.archived
          ? "Image archived. Existing messages still work."
          : "Image restored to the gallery.",
      );
    });
  }
  async function moveSelected() {
    if (!(await guard())) return;
    await run(async () => {
      const completed: string[] = [];
      try {
        for (const url of selected) {
          if (!alive.current) break;
          const item = images.find((row) => row.url === url);
          if (!item) continue;
          await update(item, { folder: destination.trim() });
          completed.push(url);
        }
      } finally {
        setSelected((rows) => rows.filter((url) => !completed.includes(url)));
        setNotice(
          `${completed.length} of ${selected.length} images moved. Any remaining selections were not confirmed.`,
        );
        await load();
      }
    });
  }
  async function upload() {
    await run(async () => {
      let count = 0;
      // Validate every file before beginning the batch.
      for (const file of files)
        if (!file.size || file.size > 10 * 1024 * 1024)
          throw new Error(`${file.name}: select an image up to 10 MB.`);
      try {
        if (files.length) {
          for (const file of files) {
            if (!alive.current) break;
            await apiUpload(
              "/manage/text-command-images/upload?name=" +
                encodeURIComponent(file.name) +
                "&category=" +
                encodeURIComponent(uploadCategory.trim()),
              file,
            );
            count++;
            setFiles((rows) => rows.filter((row) => row !== file));
          }
        } else {
          await api("/manage/text-command-images/import", "POST", {
            url: link.trim(),
            category: uploadCategory.trim(),
          });
          count++;
          setLink("");
        }
        setFolder(imageCategory(uploadCategory));
        setAdding(false);
      } finally {
        setNotice(
          `${countLabel(count, "image")} added. Check the gallery before retrying an interrupted upload.`,
        );
        await load();
      }
    });
  }
  async function sync() {
    await run(async () => {
      let cursor: string | null = null,
        count = 0;
      const seen = new Set<string>();
      do {
        const result: { indexed: number; cursor: string | null } = await api(
          "/manage/text-command-images/sync",
          "POST",
          { cursor },
        );
        count += result.indexed;
        cursor = result.cursor;
        if (cursor && seen.has(cursor))
          throw new Error(
            "Storage refresh stopped because the next page repeated. Saved images are still available.",
          );
        if (cursor) seen.add(cursor);
      } while (cursor && alive.current);
      setNotice(`Storage checked · ${count} images found.`);
      await load();
    });
  }
  const folders = [
    ...new Set([
      ...defaultImageCategories,
      ...images.map((item) => imageCategory(item.folder)).filter(Boolean),
    ]),
  ].sort();
  const matches = images.filter(
    (item) =>
      (filter === "archived" ? item.archived : !item.archived) &&
      (filter !== "used" || item.commands.length > 0) &&
      (filter !== "unused" || !item.commands.length) &&
      (folder === "*" || imageCategory(item.folder) === folder) &&
      [item.name, item.folder || "", ...item.commands].some((value) =>
        value.toLowerCase().includes(query.trim().toLowerCase()),
      ),
  );
  async function refreshGallery() {
    if (!(await guard())) return;
    setEditing(null);
    setLink("");
    setFiles([]);
    setError("");
    setNotice("");
    void load();
  }
  const updatedAt = useRefreshTime(
    loading,
    !loadFailed,
    loadFailed ? error : "",
  );
  const pages = Math.max(1, Math.ceil(matches.length / 24)),
    current = Math.min(page, pages - 1);
  return (
    <>
      {pageHeader?.(
        <RefreshControl
          updatedAt={updatedAt}
          busy={loading}
          disabled={busy}
          onRefresh={refreshGallery}
          showRefresh={!loadFailed || !error}
        />,
      )}
      <div className="image-collection">
        {dialog}
        <div className="gallery-toolbar">
          <button
            className="primary"
            disabled={busy}
            onClick={async () => {
              if (!(await guard())) return;
              setEditing(null);
              setLink("");
              setFiles([]);
              setUploadCategory(folder === "*" ? "" : folder);
              setAdding(!adding);
            }}
          >
            {adding ? "Cancel adding" : "+ Add images"}
          </button>
          {!pageHeader && (!loadFailed || !error) && (
            <RefreshButton
              busy={loading}
              disabled={busy}
              onRefresh={refreshGallery}
              label="Refresh gallery"
            />
          )}
        </div>
        <LoadError
          message={error}
          onRetry={loadFailed ? () => void refreshGallery() : undefined}
          busy={loading}
          disabled={busy}
        />
        {notice && <p role="status">{notice}</p>}
        {adding && (
          <section className="gallery-upload" aria-label="Add images">
            <label>
              Category
              <input
                disabled={busy}
                list="gallery-folder-options"
                maxLength={120}
                value={uploadCategory}
                onChange={(e) => setUploadCategory(e.target.value)}
                placeholder="Unsorted"
              />
            </label>
            <label>
              Select files
              <input
                type="file"
                multiple
                disabled={busy || !!link.trim()}
                accept="image/png,image/jpeg,image/gif,image/webp"
                onChange={(e) => {
                  setFiles(Array.from(e.target.files || []));
                  e.target.value = "";
                }}
              />
            </label>
            {files.length > 0 && (
              <p>
                {files.length} selected ·{" "}
                {files.map((file) => file.name).join(", ")}
              </p>
            )}
            <label>
              Or paste an image link
              <input
                type="url"
                disabled={busy || files.length > 0}
                value={link}
                onChange={(e) => setLink(e.target.value)}
                placeholder="https://…"
              />
            </label>
            <small>
              PNG, JPG, GIF or WebP · up to 10 MB each. Images are added when
              you save.
            </small>
            <button
              aria-busy={busy || undefined}
              disabled={busy || (!files.length && !link.trim())}
              onClick={() => void upload()}
            >
              {busy ? "Adding…" : "Save images"}
            </button>
          </section>
        )}
        <ListToolbar
          className="gallery-filters"
          search={
            <div className="roster-ui roster-ui-input">
              <div className="roster-ui-input-control">
                <input
                  aria-label="Find an image"
                  {...searchInputProps}
                  type="search"
                  value={query}
                  onChange={async (e) => {
                    const value = e.currentTarget.value;
                    if (!(await guard())) return;
                    setEditing(null);
                    setQuery(value);
                  }}
                  placeholder="Name, category or command"
                />
              </div>
            </div>
          }
          scope={
            <>
              <label>
                Category
                <select
                  disabled={busy}
                  value={folder}
                  onChange={async (e) => {
                    const value = e.currentTarget.value;
                    if (!(await guard())) return;
                    setEditing(null);
                    setFolder(value);
                    setSelected([]);
                  }}
                >
                  <option value="*">All images</option>
                  {folders.map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                  <option value="">Unsorted</option>
                </select>
              </label>
              <label>
                Status
                <select
                  disabled={busy}
                  value={filter}
                  onChange={async (e) => {
                    const value = e.currentTarget.value;
                    if (!(await guard())) return;
                    setEditing(null);
                    setFilter(value);
                    setSelected([]);
                  }}
                >
                  <option value="active">Available</option>
                  <option value="used">Used by commands</option>
                  <option value="unused">No command use</option>
                  <option value="archived">Archived</option>
                </select>
              </label>
            </>
          }
        />
        {selected.length > 0 && (
          <section className="gallery-bulk" aria-label="Move selected images">
            <strong>{selected.length} selected</strong>
            <label>
              Move to category
              <input
                disabled={busy}
                value={destination}
                list="gallery-folder-options"
                maxLength={120}
                onChange={(e) => setDestination(e.target.value)}
              />
            </label>
            <button
              disabled={busy || !destination.trim()}
              onClick={() => void moveSelected()}
            >
              Move images
            </button>
            <button disabled={busy} onClick={() => setSelected([])}>
              Clear selection
            </button>
          </section>
        )}
        {loading ? (
          <p role="status">Loading images…</p>
        ) : (
          <>
            <p className="small">
              {countLabel(matches.length, "image")} ·{" "}
              {formatNumber(selected.length)} selected
            </p>
            <div className="command-image-grid">
              {matches.slice(current * 24, (current + 1) * 24).map((item) => (
                <article key={item.url}>
                  <label className="gallery-select">
                    <input
                      type="checkbox"
                      disabled={busy}
                      checked={selected.includes(item.url)}
                      onChange={(e) =>
                        setSelected((rows) =>
                          e.target.checked
                            ? [...rows, item.url]
                            : rows.filter((url) => url !== item.url),
                        )
                      }
                    />
                    <strong>{item.name}</strong>
                  </label>
                  {failed.includes(item.url) ? (
                    <div className="image-unavailable">Preview unavailable</div>
                  ) : (
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noreferrer"
                      aria-label={`Open ${item.name}`}
                    >
                      <img
                        width={300}
                        height={150}
                        loading="lazy"
                        src={item.url}
                        alt={item.name}
                        onError={() => setFailed((rows) => [...rows, item.url])}
                      />
                    </a>
                  )}
                  <small>
                    {imageCategory(item.folder) || "Unsorted"} ·{" "}
                    {countLabel(item.commands.length, "command")}
                  </small>
                  <div className="gallery-card-actions">
                    {onChoose && (
                      <button
                        className="primary"
                        disabled={busy || item.archived}
                        onClick={async () => {
                          if (await guard()) onChoose(item.url);
                        }}
                      >
                        Use image
                      </button>
                    )}
                    {!onChoose && (
                      <button
                        onClick={async () => {
                          try {
                            await navigator.clipboard.writeText(item.url);
                            setCopied(item.url);
                          } catch {
                            setLoadFailed(false);
                            setError("Open the image and copy its address.");
                          }
                        }}
                      >
                        {copied === item.url ? "Copied" : "Copy link"}
                      </button>
                    )}
                    <button
                      disabled={busy}
                      aria-expanded={editing?.url === item.url}
                      onClick={async () => {
                        if (!(await guard())) return;
                        setEditing(editing?.url === item.url ? null : item);
                        setName(item.name);
                        setCategory(imageCategory(item.folder));
                      }}
                    >
                      Details
                    </button>
                  </div>
                  {editing?.url === item.url && (
                    <div className="gallery-edit">
                      <label>
                        Name
                        <input
                          disabled={busy}
                          maxLength={120}
                          value={name}
                          onChange={(e) => setName(e.target.value)}
                        />
                      </label>
                      <label>
                        Category
                        <input
                          disabled={busy}
                          maxLength={120}
                          list="gallery-folder-options"
                          value={category}
                          onChange={(e) => setCategory(e.target.value)}
                        />
                      </label>
                      <p>
                        {item.commands.length
                          ? `Commands: ${item.commands.join(", ")}`
                          : "No command use found. This image may be used elsewhere."}
                      </p>
                      <p>
                        Names and categories keep the same link. Archiving hides
                        the image without breaking existing messages.
                      </p>
                      <button
                        disabled={busy || !name.trim() || !dirty}
                        onClick={() => void saveDetails(item)}
                      >
                        Save details
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => void archive(item)}
                      >
                        {item.archived ? "Restore image" : "Archive image"}
                      </button>
                    </div>
                  )}
                </article>
              ))}
            </div>
            {!matches.length && !error && (
              <p>No images match. Change filters or add an image.</p>
            )}
            {pages > 1 && (
              <nav className="gallery-pages" aria-label="Image pages">
                <button
                  disabled={busy || current === 0}
                  onClick={async () => {
                    if (await guard()) {
                      setEditing(null);
                      setPage(current - 1);
                    }
                  }}
                >
                  Previous
                </button>
                <span>
                  Page {current + 1} of {pages}
                </span>
                <button
                  disabled={busy || current === pages - 1}
                  onClick={async () => {
                    if (await guard()) {
                      setEditing(null);
                      setPage(current + 1);
                    }
                  }}
                >
                  Next
                </button>
              </nav>
            )}
          </>
        )}
        <details className="gallery-storage">
          <summary>Storage tools</summary>
          <p>
            Look for images added outside this gallery. Existing names and
            categories are kept.
          </p>
          <button
            disabled={busy || loading}
            onClick={async () => {
              if (await guard()) void sync();
            }}
          >
            Check storage for images
          </button>
        </details>
        <datalist id="gallery-folder-options">
          {folders.map((value) => (
            <option key={value} value={value} />
          ))}
        </datalist>
      </div>
    </>
  );
}
