import { useState, type ReactNode } from "react";
import discordMarkdownPlugin from "./discordMarkdownPlugin";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkEmoji from "remark-emoji";
import "./DiscordPreview.css";
import goldFooter from "./assets/gold-footer.png";
export type PreviewPart = {
  type?:
    | "text"
    | "container"
    | "separator"
    | "media"
    | "row"
    | "button"
    | "select"
    | "section"
    | "thumbnail"
    | "file";
  size?: number;
  spoiler?: boolean;
  text?: string;
  accent?: string;
  divider?: boolean;
  spacing?: number;
  children?: PreviewPart[];
  items?: {
    url: string | null;
    description?: string;
    spoiler?: boolean;
    bundledImage?: "gold-footer";
  }[];
  url?: string | null;
  description?: string;
  label?: string;
  style?: string | number;
  emoji?: string | null;
  placeholder?: string;
  options?: { label: string; description?: string; emoji?: string | null }[];
  accessory?: PreviewPart;
};
export { previewUrl, discordMarkdown } from "./previewFormatting";
import { previewUrl, discordMarkdown } from "./previewFormatting";
function PreviewImage({
  url,
  description,
  emoji = false,
  bundledImage,
}: {
  url?: string | null;
  description?: string;
  emoji?: boolean;
  bundledImage?: "gold-footer";
}) {
  const [failed, setFailed] = useState(false);
  const src = bundledImage === "gold-footer" ? goldFooter : previewUrl(url);
  return src && !failed ? (
    <img
      className={emoji ? "discord-emoji" : "discord-preview-image"}
      src={src}
      alt={description || "Message image"}
      width={emoji ? 22 : undefined}
      height={emoji ? 22 : undefined}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
    />
  ) : (
    <span className="discord-image-placeholder">
      {emoji ? description : "▧ " + (description || "Image unavailable")}
    </span>
  );
}
function Spoiler({
  children,
  label = "Show spoiler",
}: {
  children: ReactNode;
  label?: string;
}) {
  const [revealed, setRevealed] = useState(false);
  return revealed ? (
    <>{children}</>
  ) : (
    <button
      type="button"
      className="discord-spoiler-cover"
      onClick={() => setRevealed(true)}
    >
      {label}
    </button>
  );
}
function Media({
  item,
}: {
  item: {
    url?: string | null;
    description?: string;
    spoiler?: boolean;
    bundledImage?: "gold-footer";
  };
}) {
  const url = previewUrl(item.url);
  const body =
    url && /\.(mp4|webm|mov|m4v)(?:[?#]|$)/i.test(url) ? (
      <video
        className="discord-preview-video"
        src={url}
        controls
        preload="none"
        aria-label={item.description || "Video preview"}
      />
    ) : (
      <PreviewImage
        url={item.url}
        description={item.description}
        bundledImage={item.bundledImage}
      />
    );
  return item.spoiler ? (
    <Spoiler label="Show hidden media">{body}</Spoiler>
  ) : (
    body
  );
}
export function DiscordText({ text }: { text: string }) {
  return (
    <div className="discord-markdown">
      <Markdown
        remarkPlugins={[remarkGfm, remarkEmoji, discordMarkdownPlugin]}
        skipHtml
        urlTransform={(url) => previewUrl(url) || ""}
        components={{
          span: ({ className, children }) =>
            className === "discord-spoiler-text" ? (
              <Spoiler>{children}</Spoiler>
            ) : (
              <span className={className}>{children}</span>
            ),
          a: ({ children }) => (
            <span className="discord-preview-link">{children}</span>
          ),
          img: ({ src, alt }) => (
            <PreviewImage
              key={src}
              url={src}
              description={alt?.replace(/^emoji:/, "")}
              emoji={alt?.startsWith("emoji:")}
            />
          ),
        }}
      >
        {discordMarkdown(text)}
      </Markdown>
    </div>
  );
}
function Part({ part }: { part: PreviewPart }) {
  const children = part.children?.map((child, i) => (
    <Part key={i} part={child} />
  ));
  switch (part.type) {
    case "container": {
      const card = (
        <div
          className="discord-container"
          style={{
            borderLeftColor: /^#[0-9a-f]{6}$/i.test(part.accent || "")
              ? part.accent
              : undefined,
          }}
        >
          {children}
        </div>
      );
      return part.spoiler ? (
        <Spoiler label="Show hidden card">{card}</Spoiler>
      ) : (
        card
      );
    }
    case "separator":
      return (
        <div style={{ paddingBlock: part.spacing === 2 ? 12 : 4 }}>
          {part.divider === false ? null : <hr />}
        </div>
      );
    case "media":
      return (
        <div className="discord-media">
          {part.items?.map((item, i) => (
            <Media key={(item.url || "missing") + i} item={item} />
          ))}
        </div>
      );
    case "thumbnail":
      return (
        <div className="discord-thumbnail">
          <Media key={part.url} item={part} />
        </div>
      );
    case "row":
      return <div className="discord-button-row">{children}</div>;
    case "button":
      return (
        <span
          className={`discord-mock-button discord-style-${part.style}`}
          aria-label={`Preview button: ${part.label || "Button"}`}
        >
          {part.emoji && <DiscordText text={part.emoji} />}{" "}
          {part.label || "Button"}
          {part.url ? " ↗" : ""}
        </span>
      );
    case "select":
      return (
        <details className="discord-mock-select">
          <summary>{part.placeholder || "Select an option"} ⌄</summary>
          {part.options?.map((option, i) => (
            <div className="discord-preview-option" key={i}>
              {option.label}
            </div>
          ))}
        </details>
      );
    case "file": {
      const file = (
        <div className="discord-preview-file">
          📎 <strong>{part.label || "Upload a file"}</strong>
          {part.size ? (
            <small>
              {part.size < 1024
                ? part.size + " B"
                : (part.size / 1024).toFixed(1) + " KB"}
            </small>
          ) : null}
        </div>
      );
      return part.spoiler ? (
        <Spoiler label="Show hidden file">{file}</Spoiler>
      ) : (
        file
      );
    }
    case "section":
      return (
        <div className="discord-section">
          <div>{children}</div>
          {part.accessory && <Part part={part.accessory} />}
        </div>
      );
    default:
      return <DiscordText text={part.text || ""} />;
  }
}
export default function DiscordPreview({
  parts,
  label = "Message preview",
  status,
  caption = "Approximate Discord view. Preview buttons do not send or open anything.",
}: {
  parts: PreviewPart[];
  label?: string;
  status?: string;
  caption?: string;
}) {
  return (
    <section className="discord-preview" aria-label={label}>
      <header>
        <strong>{label}</strong>
        <span>LIVE PREVIEW</span>
      </header>
      <small className="discord-preview-caption">{caption}</small>
      {status && (
        <p className="discord-preview-status" role="status">
          {status}
        </p>
      )}
      <div className="discord-chat">
        <div className="discord-bot-avatar" aria-hidden="true">
          WU
        </div>
        <div className="discord-message">
          <div className="discord-author">
            <strong>WU Wizard</strong>
            <span>APP</span>
            <small>Preview</small>
          </div>
          {parts.length ? (
            parts.map((part, i) => <Part key={i} part={part} />)
          ) : (
            <p className="discord-empty">Your message will appear here.</p>
          )}
        </div>
      </div>
    </section>
  );
}
