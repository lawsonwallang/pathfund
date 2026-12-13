/** The dashed warning box listing what the student should confirm before applying. */
export function CheckFirstBox({ notes }: { notes: string[] }) {
  return (
    <div className="rounded-lg border border-dashed border-warn-line px-4 py-3 text-sm text-warn">
      <p className="font-medium">Check first:</p>
      <ul className="mt-1 list-disc pl-5">
        {notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </div>
  );
}
