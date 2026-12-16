# MARKET-MIND-AI Python Skill Registry

Skill definitions are version-controlled as individual `SKILL.md` files. A registry entry is metadata, not proof that an agent has executed the skill.

Planned lifecycle:
1. Import or author a skill.
2. Validate frontmatter, instructions, declared tools and dependencies.
3. Review permissions and provenance.
4. Approve and version the skill.
5. Assign it to an agent profile.
6. Execute only in the approved isolated runtime.
7. Record invocation metadata, result status and errors.

Never permit a skill to request secrets, unrestricted filesystem access, arbitrary network access, broker execution or wallet signing.
