import { useState } from "react";

// Chips editor: type and press Enter or comma to add; click × to remove; Backspace on empty removes last.
export default function TagInput({ value = [], onChange, placeholder = "Type and press Enter" }) {
  const [draft, setDraft] = useState("");

  function add(raw) {
    const items = raw.split(",").map((s) => s.trim()).filter(Boolean);
    const lower = value.map((v) => v.toLowerCase());
    const fresh = items.filter((i) => !lower.includes(i.toLowerCase()));
    if (fresh.length) onChange([...value, ...fresh]);
    setDraft("");
  }

  function onKeyDown(e) {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      if (draft.trim()) add(draft);
    } else if (e.key === "Backspace" && !draft && value.length) {
      onChange(value.slice(0, -1));
    }
  }

  return (
    <div className="tag-input">
      {value.map((tag) => (
        <span className="tag" key={tag}>
          {tag}
          <button type="button" onClick={() => onChange(value.filter((t) => t !== tag))} aria-label={`Remove ${tag}`}>
            ×
          </button>
        </span>
      ))}
      <input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={onKeyDown}
        onBlur={() => draft.trim() && add(draft)}
        placeholder={value.length ? "" : placeholder}
      />
    </div>
  );
}
