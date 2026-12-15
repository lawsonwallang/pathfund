# TODO

Known issues, not fixed yet.

- **Study-at mislabel: 2027 American Public Service Scholarship** (pvamu, external section,
  `pvamu:https://pvamu.academicworks.com/opportunities/17657`). The extraction put College of
  the Desert, CSU Bakersfield and UC Riverside in `schools`. Those are past winners' schools, not
  a destination. `study_at_schools` (validation/rules.py) still removes the restriction, which is
  right because the award is nationwide, but it moves those schools to `study_at`, which is wrong.
  Possible fix: the extraction should ignore schools named only as past winners', or validation
  should mark this kind of value apart from a real destination.
