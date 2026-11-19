# Artifact and retention policy

Generated data live under `.waterpot/`, `artifacts/`, `runs/`, or `restored/`
and are ignored by Git. The content-addressed store has a hard default cap of
25 GiB (25 × 1024³ bytes). It hashes before insertion, reuses identical
objects, writes through a `.partial` file, verifies the copied checksum, and
refuses an insertion whose declared size would exceed the cap.

SQLite records connect each imported plan and run request to model, protocol, seed, environment,
source commit, LAMMPS build, hardware, artifacts, status, metrics, and analysis
revision. Dependencies name their required status. Attempt rows retain timing,
environment hashes, exit codes, failure classes, and staging paths. Worker
leases recover expired `running` work as `interrupted`, and capacity
reservations include staging and checkpoints before launch. Request hashing
enables deduplication; independent replicas use an explicit replica index.
Failed runs retain status and failure metadata. A
restart must write a new artifact before atomically replacing or linking the
previous checkpoint; evidence is never overwritten in place.

Staging uses `.waterpot/work/RUN_ID/ATTEMPT/`. It is deleted only after every
file is hashed, inserted, attached, and the attempt becomes `complete`; failed
or interrupted staging is retained. Completed run records are immutable.

The numbered release ZIP files are intentionally ignored. `waterpot release
verify` verifies every archive that is locally available and reports absent
parts as `not-downloaded`.
