# Coding style

- Write a comment or docstring only when it says something the code does not
  show, such as a risk of losing data or an argument that is easy to misread.
- Leave self-explanatory functions without a docstring.
- Keep comments and docstrings to a few lines.

## Layout

These apply to every language in the repo. The goal is code that a colleague can
read and review quickly, with nothing in it that the app does not need.

- Wrap code at 100 characters, and wrap sooner when one entry per line reads
  better.
- Wrap Markdown files at 80 characters, including tables, code blocks and
  prompts.
- Put one statement on each line.
- Separate the steps of a function with a blank line, such as reading the input,
  querying and building the reply.
- Write an object or array with three or more entries one entry per line, even
  when it would fit on one line. Keep one or two short entries on one line.
- Split a long condition or chain over several lines, or name its parts with
  local constants.
- Write comments that stand on their own: say what the code does and why,
  without pointing to outside docs, tickets or conversations.

## Python

- Put the opening and closing docstring quotes on their own lines, with the text
  starting on the line after the opening quotes.
- Put the body of a function or class on its own line, even when it is only
  `...` or `pass`.

## Documentation and comments

- Say what to do instead of what to avoid. For example, write "Keep at least one
  member in every workspace".
- Keep negative statements rare, for facts that are clearest that way, such as a
  security limit.
- Describe only the current state, for a reader who is seeing the repo for the
  first time.
- Leave out earlier approaches, what changed and the discussion behind it.
- Use bold rarely, and keep list items in plain text.
- Use a table for a list of short points that each have a reason or a matching
  value.
