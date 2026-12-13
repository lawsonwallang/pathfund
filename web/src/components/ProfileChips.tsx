import { profileChips, type ProfileForm } from "@/lib/profile";
import { Chip } from "./Chip";

/** The saved profile as chips, with an "edit" link that reopens the form. */
export function ProfileChips({ form, onEdit }: { form: ProfileForm; onEdit: () => void }) {
  const chips = profileChips(form);
  return (
    <section aria-label="Your profile" className="flex flex-wrap items-center gap-2">
      {chips.length === 0 ? (
        <Chip>no details: showing everything</Chip>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {chips.map((chip) => (
            <li key={chip}>
              <Chip>{chip}</Chip>
            </li>
          ))}
        </ul>
      )}
      <button
        type="button"
        onClick={onEdit}
        className="min-h-11 px-1 text-sm text-muted underline underline-offset-4 hover:text-fg"
      >
        edit<span className="sr-only"> profile</span>
      </button>
    </section>
  );
}
