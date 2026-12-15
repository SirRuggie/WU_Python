import { useEffect, useId, useRef, useState } from "react";
import { Upload } from "lucide-react";
import { Button } from "../rosterUi/primitives";
import { searchInputProps } from "../inputProps";
import DiscordIdentity from "../DiscordIdentity";
import RolePicker, { type RoleChoice } from "../RolePicker";
import ChannelCombobox from "../ChannelCombobox";
import SearchPicker from "../SearchPicker";
import type { AnnouncementChannel } from "../announcements";
import type { Clan } from "./types";
import "./ClanFields.css";
type Choice = { id: string; name: string; avatar_url?: string };
type Props = {
  section: string;
  draft: Clan;
  saved: Clan | null;
  disabled: boolean;
  dirty: boolean;
  data: { types: string[]; town_halls: string[] };
  channels: AnnouncementChannel[];
  roles: RoleChoice[];
  memberQuery: string;
  setMemberQuery: (value: string) => void;
  members: Choice[];
  memberError: string;
  change: (key: string, value: string) => void;
  action: (kind: "emoji" | "thread") => Promise<void>;
  upload: (slot: string, file?: File) => Promise<void>;
};
export default function ClanFields({
  section,
  draft,
  saved,
  disabled,
  dirty,
  data,
  channels,
  roles,
  memberQuery,
  setMemberQuery,
  members,
  memberError,
  change,
  action,
  upload,
}: Props) {
  const fileInputs = useRef<Record<string, HTMLInputElement | null>>({});
  const [selectedFiles, setSelectedFiles] = useState<Record<string, string>>(
    {},
  );
  const uploadId = useId();
  useEffect(() => setSelectedFiles({}), [draft.tag]);
  return (
    <fieldset disabled={disabled}>
      {section === "Details" && (
        <>
          <label>
            Clan type
            <select
              value={draft.type}
              onChange={(e) => change("type", e.target.value)}
            >
              <option value="">Not set</option>
              {data.types.map((type) => (
                <option key={type}>{type}</option>
              ))}
            </select>
          </label>
          <label>
            Minimum Town Hall
            <select
              value={draft.th_requirements}
              onChange={(e) => change("th_requirements", e.target.value)}
            >
              <option value="">Not set</option>
              {draft.th_requirements &&
                !data.town_halls.includes(draft.th_requirements) && (
                  <option value={draft.th_requirements}>
                    TH {draft.th_requirements}
                  </option>
                )}
              {data.town_halls.map((th) => (
                <option key={th} value={th}>
                  TH {th}
                </option>
              ))}
            </select>
          </label>
          <label>
            Clan profile link
            <input
              type="url"
              value={draft.profile}
              onChange={(e) => change("profile", e.target.value)}
            />
          </label>
        </>
      )}
      {section === "Roles" && (
        <>
          <label>
            Find clan leader
            <input
              {...searchInputProps}
              type="search"
              placeholder="Member name or Discord ID"
              value={memberQuery}
              onChange={(e) => setMemberQuery(e.target.value)}
            />
          </label>
          {memberError && <p role="alert">{memberError}</p>}
          <SearchPicker
            label="Clan leader"
            value={draft.leader_id}
            options={members.map((m) => ({ value: m.id, label: m.name }))}
            fallback={{
              value: draft.leader_id,
              label: "Current leader unavailable",
            }}
            clearable
            placeholder="Not set"
            searchPlaceholder="Search clan leaders"
            emptyText="No members match."
            onChange={(value) => change("leader_id", value)}
          />
          {members.find((member) => member.id === draft.leader_id) && (
            <DiscordIdentity
              userId={draft.leader_id}
              resolvedMember={{
                id: draft.leader_id,
                display_name: members.find(
                  (member) => member.id === draft.leader_id,
                )?.name,
                avatar_url: members.find(
                  (member) => member.id === draft.leader_id,
                )?.avatar_url,
              }}
              variant="compact"
            />
          )}
          {[
            ["leader_role_id", "Leader role"],
            ["role_id", "Clan role"],
          ].map(([key, label]) => (
            <div key={key}>
              <p>
                {label}:{" "}
                <span title={draft[key]}>
                  {draft[key]
                    ? roles.find((role) => role.id === draft[key])?.name ||
                      "Unavailable role"
                    : "Not set"}
                </span>
              </p>
              <RolePicker
                roles={roles}
                selected={[draft[key]]}
                disabled={disabled}
                label={`Find ${label.toLowerCase()}`}
                onChoose={(role) => change(key, role.id)}
              />
              <Button
                type="button"
                disabled={disabled || !draft[key]}
                onClick={() => change(key, "")}
              >
                Clear {label.toLowerCase()}
              </Button>
            </div>
          ))}
        </>
      )}
      {section === "Channels" && (
        <>
          {[
            ["chat_channel_id", "Chat channel"],
            ["announcement_id", "Announcement channel"],
            ["rules_channel_id", "Rules channel"],
            ["leadership_channel_id", "Leadership channel"],
            ["thread_id", "Clan thread"],
          ].map(([key, label]) => (
            <div key={key}>
              <ChannelCombobox
                label={label}
                channels={channels.filter((c) =>
                  key === "thread_id"
                    ? [10, 11, 12].includes(c.type)
                    : [0, 5].includes(c.type),
                )}
                value={draft[key]}
                disabled={disabled}
                onChange={(value) => change(key, value)}
              />
            </div>
          ))}
          <Button
            type="button"
            disabled={dirty || disabled}
            onClick={() => void action("thread")}
          >
            Find or create clan thread
          </Button>
          {dirty && <small>Save changes before creating a thread.</small>}
        </>
      )}
      {section === "Artwork" && (
        <>
          {["logo", "banner"].map((slot) => (
            <div className="clan-artwork" key={slot}>
              <label>
                {slot === "logo" ? "Clan logo" : "Clan banner"}
                <input
                  type="url"
                  placeholder="Paste an image link"
                  value={draft[slot]}
                  onChange={(e) => change(slot, e.target.value)}
                />
              </label>
              {draft[slot] && (
                <img
                  src={draft[slot]}
                  alt={slot === "logo" ? "Clan logo" : "Clan banner"}
                  loading="lazy"
                />
              )}
              <div className="clan-artwork-actions">
                <Button
                  type="button"
                  disabled={!draft[slot]}
                  onClick={() => void upload(slot)}
                >
                  Upload {slot} from link
                </Button>
                <div className="clan-artwork-file-upload">
                  <Button
                    icon={Upload}
                    disabled={disabled}
                    aria-describedby={`${uploadId}-${slot}-upload-help`}
                    onClick={() => fileInputs.current[slot]?.click()}
                  >
                    Upload {slot}
                  </Button>
                  <small id={`${uploadId}-${slot}-upload-help`}>
                    PNG, JPG, GIF or WEBP · up to 10 MB
                  </small>
                  <input
                    ref={(element) => {
                      fileInputs.current[slot] = element;
                    }}
                    type="file"
                    hidden
                    accept="image/png,image/jpeg,image/gif,image/webp"
                    aria-label={`Choose ${slot} file`}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      e.target.value = "";
                      if (file) {
                        setSelectedFiles((current) => ({
                          ...current,
                          [slot]: file.name,
                        }));
                        void upload(slot, file);
                      }
                    }}
                  />
                  {selectedFiles[slot] && (
                    <span role="status">{selectedFiles[slot]}</span>
                  )}
                </div>
              </div>
            </div>
          ))}
          <label>
            Discord clan emoji
            <input
              placeholder="<:name:emoji_id>"
              value={draft.emoji}
              onChange={(e) => change("emoji", e.target.value)}
            />
          </label>
          <Button
            type="button"
            disabled={dirty || !saved?.logo || disabled}
            onClick={() => void action("emoji")}
          >
            Create emoji from saved logo
          </Button>
          {dirty && <small>Save artwork before creating the emoji.</small>}
        </>
      )}
    </fieldset>
  );
}
