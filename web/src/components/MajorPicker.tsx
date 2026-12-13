"use client";

import { useId, useState } from "react";
import { useRequest } from "@/hooks/useRequest";
import { fetchMajors } from "@/lib/api";
import { UNDECIDED } from "@/lib/majors";
import { MAX_MAJORS } from "@/lib/profile";
import { MajorCombobox } from "./MajorCombobox";

/** Up to two major pickers fed by GET /majors. "Undecided / not listed" sends no majors. */
export function MajorPicker({
  majors,
  onChange,
}: {
  majors: string[];
  onChange: (majors: string[]) => void;
}) {
  const id = useId();
  const [choices] = useRequest("majors", fetchMajors);
  // One slot per picker: a major, UNDECIDED, or "" (nothing picked yet).
  const [slots, setSlots] = useState<string[]>(majors.length > 0 ? majors : [""]);
  const options = choices.status === "done" ? choices.data : [];

  function setSlotsAndForm(next: string[]) {
    setSlots(next);
    onChange(next.filter((slot) => slot !== "" && slot !== UNDECIDED));
  }

  function setSlot(index: number, value: string) {
    // Undecided means no majors at all, so it also drops the second picker.
    const next = value === UNDECIDED ? [UNDECIDED] : slots.map((s, i) => (i === index ? value : s));
    setSlotsAndForm(next);
  }

  const canAdd =
    slots.length < MAX_MAJORS && slots.every((slot) => slot !== "" && slot !== UNDECIDED);

  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1.5 text-sm font-medium">Major</legend>
      {slots.map((slot, index) => (
        <div key={index} className="flex items-center gap-2">
          <div className="flex-1">
            <MajorCombobox
              id={`${id}-${index}`}
              label={index === 0 ? "Major" : "Second major"}
              majors={options}
              value={slot}
              exclude={slots.filter((_, i) => i !== index)}
              withUndecided={index === 0}
              onChange={(value) => setSlot(index, value)}
              describedBy={choices.status === "error" ? `${id}-error` : undefined}
            />
          </div>
          {index > 0 && (
            <button
              type="button"
              onClick={() => setSlotsAndForm(slots.filter((_, i) => i !== index))}
              className="min-h-11 px-2 text-sm text-muted underline underline-offset-4 hover:text-fg"
            >
              remove<span className="sr-only"> second major</span>
            </button>
          )}
        </div>
      ))}
      {choices.status === "error" && (
        <p id={`${id}-error`} className="text-sm text-muted">
          Couldn&apos;t load the list of majors. You can still search without one.
        </p>
      )}
      {canAdd && (
        <button
          type="button"
          onClick={() => setSlots([...slots, ""])}
          className="min-h-11 self-start text-sm text-muted underline underline-offset-4 hover:text-fg"
        >
          + add another major
        </button>
      )}
    </fieldset>
  );
}
