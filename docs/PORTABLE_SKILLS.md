# Portable reviewed SKILL.md (Personal Agent format)

The reviewed custom skills panel exports a version as a canonical UTF-8 file
named `SKILL.md`. It contains one JSON metadata object in a delimited
frontmatter block, followed by an explicit local tool requirements list and
ordered instructions. This is a restricted declarative Personal Agent format,
not an arbitrary SKILL.md interpreter. Supported steps are notes, documents,
unsent email drafts and local review reminders. The title and description
are user-authored metadata only; they never create executable commands.

To transfer:
1. In the source workspace, choose **Export SKILL.md** under an immutable skill
   version. The UI independently checks the version digest and the exact bytes'
   SHA-256 before downloading the file.
2. In a destination workspace, choose the exact file or paste its Markdown into
   **Portable SKILL.md**. The server accepts only canonical content (Windows
   CRLF is normalized), revalidates the schema, reconstructs the tool list and
   instructions, and rejects extra instructions, executable code or permissions.
3. Review the exact manifest, permissions and digest, then approve the import.
   A newly imported version is **disabled** and has no test history or standing
   permissions. Enable the exact immutable version separately, test dry-run,
   and approve any generated workflow normally.

The authenticated endpoints are GET /api/custom-skills/{skill_id}/{version}/markdown,
POST /api/custom-skills/markdown/review, and POST /api/custom-skills/markdown/import.
No bearer, vault contents, chat memory, files, skill execution state or approval
ticket is included in exports. Do not place secrets in the authored metadata.

Evidence: tests exercise actual source/destination local workspaces, a real
SKILL.md file write/read, exact hash equality, exclusive review/STOP/replay,
immutable versions, markup escaping, a real owner-authenticated loopback server
terminated and restarted on Windows, separate enablement, and a reviewed local
workflow that writes a note with exact content. Tests do not prove arbitrary
external skill compatibility or external action acceptance.
