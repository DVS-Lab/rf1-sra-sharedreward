# rf1-sra-sharedreward

## Linux2 collaboration and resume safety

Shared Reward is a collaborative lab project. Cooper and other authorized lab staff
must be able to read and write code, docs, logs, locks, derivatives and results.
Inherit the launching shell's umask (normally `0000` on Linux2); check it with
`umask` in the actual job shell, including noninteractive SSH. Do not set a
process umask, hard-code owner-only modes, preserve restrictive source modes
on transfers, or promote a private tempfile or directory as a final output.
Create normal files and directories subject to the inherited mask. Test actual
published modes, traversal and lock contention. Do not change groups, ACLs,
ownership, project boundaries or global settings without explicit authorization.

Participant-level outputs and private logs stay out of GitHub. Use authorized
lab storage; umask is not access control. Keep credentials, licenses, tokens,
SSH sockets and sensitive transient scratch protected. Do not follow links into
other datasets or edit source data during repairs. Preserve lock inodes and
running jobs; verify existing results and resume rather than recomputing.
Never weaken checksum checks, replace completion receipts, or alter volumetric
analyses to advance the bounded CIFTI pilot.
