"use client";

import { useMemo, useState } from "react";
import { useRequest } from "@/hooks/useRequest";
import { useStoredProfile } from "@/hooks/useStoredProfile";
import { fetchMatches, type Sort } from "@/lib/api";
import { EMPTY_FORM, toStudentProfile, type ProfileForm as Form } from "@/lib/profile";
import { CoverageLine } from "./CoverageLine";
import { Hero } from "./Hero";
import { ProfileChips } from "./ProfileChips";
import { ProfileForm } from "./ProfileForm";
import { Results } from "./Results";
import { ErrorState, LoadingSkeleton } from "./states";

/** The profile (chips or form) and its matches. With no saved profile, the form shows first. */
export function MatchesPage() {
  const { ready, form, save } = useStoredProfile();
  const [editing, setEditing] = useState(false);
  const [sort, setSort] = useState<Sort>("deadline");

  const profile = useMemo(() => (form ? toStudentProfile(form) : null), [form]);
  const requestKey = profile && !editing ? JSON.stringify([profile, sort]) : null;
  const [matches, retry] = useRequest(requestKey, (signal) =>
    fetchMatches(profile ?? {}, sort, signal),
  );

  function saveProfile(next: Form) {
    save(next);
    setEditing(false);
  }

  const showForm = ready && (editing || form === null);

  return (
    <>
      <Hero />
      <div className="flex flex-col gap-8">
        {showForm && form === null && <CoverageLine />}
        {showForm && (
          <ProfileForm
            initial={form ?? EMPTY_FORM}
            onSave={saveProfile}
            onCancel={form ? () => setEditing(false) : undefined}
          />
        )}
        {!showForm && form && <ProfileChips form={form} onEdit={() => setEditing(true)} />}
        {(!ready || matches.status === "loading") && <LoadingSkeleton />}
        {matches.status === "error" && <ErrorState onRetry={retry} />}
        {matches.status === "done" && form && (
          <Results data={matches.data} school={profile?.school ?? ""} onSort={setSort} />
        )}
      </div>
    </>
  );
}
