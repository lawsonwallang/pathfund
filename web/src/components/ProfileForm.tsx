"use client";

import { useId, useState } from "react";
import { MajorPicker } from "./MajorPicker";
import { SchoolSelect } from "./SchoolSelect";
import { parseGpa, YEARS, type ProfileForm as Form, type Year } from "@/lib/profile";

const FIELD = "min-h-11 w-full rounded-lg border border-line bg-bg px-3 text-[15px]";
const LABEL = "text-sm font-medium";

/** The profile form: school, majors, year, GPA and Texas residency. Every field is optional. */
export function ProfileForm({
  initial,
  onSave,
  onCancel,
}: {
  initial: Form;
  onSave: (form: Form) => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const [form, setForm] = useState<Form>(initial);
  const [gpaError, setGpaError] = useState(false);
  const update = (change: Partial<Form>) => setForm((current) => ({ ...current, ...change }));

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const invalid = parseGpa(form.gpa) === "invalid";
    setGpaError(invalid);
    if (!invalid) onSave(form);
  }

  return (
    <form onSubmit={submit} noValidate aria-label="Your profile" className="flex flex-col gap-5">
      <SchoolSelect value={form.school} onChange={(school) => update({ school })} />
      <MajorPicker majors={form.majors} onChange={(majors) => update({ majors })} />

      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-year`} className={LABEL}>
            Year
          </label>
          <select
            id={`${id}-year`}
            value={form.year}
            onChange={(event) => update({ year: event.target.value as Year | "" })}
            className={FIELD}
          >
            <option value="">Not set</option>
            {YEARS.map((year) => (
              <option key={year} value={year}>
                {year[0]?.toUpperCase() + year.slice(1)}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-gpa`} className={LABEL}>
            GPA
          </label>
          <input
            id={`${id}-gpa`}
            inputMode="decimal"
            value={form.gpa}
            onChange={(event) => update({ gpa: event.target.value })}
            placeholder="e.g. 3.5"
            aria-invalid={gpaError}
            aria-describedby={gpaError ? `${id}-gpa-error` : undefined}
            className={`${FIELD} font-mono ${gpaError ? "border-urgent" : ""}`}
          />
          {gpaError && (
            <p id={`${id}-gpa-error`} className="text-sm text-urgent">
              Enter a number from 0 to 5, or leave it blank.
            </p>
          )}
        </div>
      </div>

      <label className="flex min-h-11 items-center gap-3 text-[15px]">
        <input
          type="checkbox"
          checked={form.texasResident}
          onChange={(event) => update({ texasResident: event.target.checked })}
          className="size-5 accent-current"
        />
        Texas resident
      </label>

      <p className="text-sm text-muted">
        Every field is optional; a blank one never hides a scholarship. Your profile stays in this
        browser tab and is only used to find matches. It is never stored.
      </p>

      <div className="flex flex-wrap gap-3">
        <button
          type="submit"
          className="min-h-11 rounded-full bg-fg px-6 text-[15px] font-medium text-bg"
        >
          Find scholarships
        </button>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="min-h-11 rounded-full border border-line px-6 text-[15px] text-muted hover:text-fg"
          >
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
