"use client";

import { useId, useState } from "react";
import { filterMajors, majorLabel, UNDECIDED } from "@/lib/majors";

/** A searchable major picker (the ARIA combobox pattern): type to filter, arrow keys
 * to move, Enter to pick, Escape to close. Only a listed choice can be picked; text
 * that wasn't picked is dropped when the field loses focus. */
export function MajorCombobox({
  id,
  label,
  majors,
  value,
  exclude,
  withUndecided,
  onChange,
  describedBy,
}: {
  id: string;
  label: string;
  majors: string[];
  value: string; // "" = nothing picked
  exclude: string[];
  withUndecided: boolean;
  onChange: (value: string) => void;
  describedBy?: string;
}) {
  const listId = useId();
  const [query, setQuery] = useState<string | null>(null); // null: not typing, show the value
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);

  const options = filterMajors(majors, query ?? "", { exclude, withUndecided });
  const optionId = (index: number) => `${listId}-${index}`;

  function pick(option: string) {
    onChange(option);
    setQuery(null);
    setOpen(false);
  }

  function move(step: number) {
    setOpen(true);
    setActive((index) => (open ? (index + step + options.length) % options.length : 0));
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      move(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Enter" && open) {
      event.preventDefault(); // pick, don't submit the form
      const option = options[active];
      if (option !== undefined) pick(option);
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      setOpen(false);
      setQuery(null);
    }
  }

  return (
    <div className="relative">
      <input
        id={id}
        type="text"
        role="combobox"
        aria-label={label}
        aria-autocomplete="list"
        aria-expanded={open}
        aria-controls={listId}
        aria-activedescendant={open && options.length > 0 ? optionId(active) : undefined}
        aria-describedby={describedBy}
        autoComplete="off"
        placeholder="Type to search majors"
        value={query ?? (value ? majorLabel(value) : "")}
        onChange={(event) => {
          setQuery(event.target.value);
          setActive(0);
          setOpen(true);
          if (value) onChange("");
        }}
        onClick={() => setOpen(true)}
        onKeyDown={onKeyDown}
        onBlur={() => {
          setOpen(false);
          setQuery(null);
        }}
        className="min-h-11 w-full rounded-lg border border-line bg-bg px-3 text-[15px]"
      />
      <ul
        id={listId}
        role="listbox"
        aria-label="Majors"
        hidden={!open}
        className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-line bg-bg py-1"
      >
        {options.length === 0 && (
          <li
            role="presentation"
            className="flex min-h-11 items-center px-3 text-[15px] text-muted"
          >
            No matching major
          </li>
        )}
        {options.map((option, index) => (
          <li
            key={option}
            id={optionId(index)}
            role="option"
            aria-selected={option === value}
            // mousedown (not click) so the input doesn't blur and close the list first
            onMouseDown={(event) => {
              event.preventDefault();
              pick(option);
            }}
            ref={(element) => {
              if (element && index === active && open) element.scrollIntoView({ block: "nearest" });
            }}
            className={`flex min-h-11 cursor-pointer items-center px-3 text-[15px] ${
              index === active ? "bg-chip" : ""
            } ${option === UNDECIDED ? "text-muted" : ""}`}
          >
            {majorLabel(option)}
          </li>
        ))}
      </ul>
    </div>
  );
}
