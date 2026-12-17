# tool for efficiently finding words/audios in all chapters according to regex
# for first use (or whenever content.txt is updated), run split_chapters.py to split content.txt into its chapters
# after, simply run python find_tokens.py within the venv

import re
import os
import pympi
from foma import FST
from foma_apply import apply_down
import functools
import subprocess
import tempfile
import tkinter as tk
from tkinter import font, messagebox, ttk
from dataclasses import dataclass

CHAPTER_START = 1
CHAPTER_END = 33
MISSING_CHAPTERS = [21, 23, 26, 31]
CONTEXT_WORDS = 3
HOME_WIDTH = 830
HOME_HEIGHT = 340

# sound classes usable in the regex when "Allow classes" is checked
# c and g check the letter after them with a lookahead, so it's not part of the match; likewise t and d
# aren't plosives when they start an affricate (ts, tch, dz, dj), nor c when it's part of ch; the fricatives
# look behind the same way, so the s, z, j and ch of an affricate, and the h of ch, don't count on their own
# the doubled letters bb, cc, ll, mm, nn, pp, rr, ss, tt and vv count as one unit: the pair matches together,
# and neither letter of it matches on its own
VOWELS = "[aeiouàâéèëìòù]"
PLOSIVES = "([kqx]|bb|(?<!b)b(?!b)|pp|(?<!p)p(?!p)|tt|(?<!t)t(?!t|s|ch)|d(?![zj])|g(?![neiéèëì])|cc(?![eiéèëìh])|(?<!c)c(?![eiéèëìhc]))"
NASALS = "(nn|(?<!n)n(?!n)|mm|(?<!m)m(?!m)|gn)"
FRICATIVES = "(f|ç|vv|(?<!v)v(?!v)|ss|(?<![ts])s(?!s)|(?<!d)[zj]|(?<!c)h|g(?=[eiéèëì])|cc(?=[eiéèëì])|(?<!c)c(?=[eiéèëì])|(?<!t)ch)"
AFFRICATES = "(ts|dz|tch|dj)"
APPROXES = "[yw]"
LIQUIDS = "(rr|(?<!r)r(?!r)|ll|(?<!l)l(?!l))"
OBSTRUENTS = f"({PLOSIVES}|{FRICATIVES}|{AFFRICATES})"
SONORANTS = f"({NASALS}|{LIQUIDS})"
CONSONANTS = f"({OBSTRUENTS}|{SONORANTS}|{APPROXES})"
# (name, letter in the regex, what it allows, what it becomes)
CLASSES = [
    ("Vowels", "V", "a, e, i, o, u, à, â, é, è, ë, ì, ò, ù", VOWELS),
    ("Consonants", "C", "Obstruents, Sonorants, Approxes", CONSONANTS),
    ("Plosives", "P", "b, bb, p, pp, t, tt, d, k, q, x; hard g, c, and cc", PLOSIVES),
    ("Nasals", "N", "n, nn, m, mm, gn", NASALS),
    ("Fricatives", "F", "f, ç, v, vv, s, ss, z, j, h, ch; soft g, c, and cc", FRICATIVES),
    ("Affricates", "A", "ts, dz, tch, dj", AFFRICATES),
    ("Approxes", "X", "y, w", APPROXES),
    ("Liquids", "L", "l, ll, r, rr", LIQUIDS),
    ("Obstruents", "O", "Plosives, Fricatives, Affricates", OBSTRUENTS),
    ("Sonorants", "S", "Nasals, Liquids", SONORANTS),
]

@dataclass
class FoundWord:
    word: str
    chapter: int
    start: float
    end: float
    before: str
    after: str
    line: int = 0  # index of the line it was found on, the same in stripped/ and raw/

# identifies the word with the match, treating any whitespace (spaces, tabs, newlines) as a word boundary
def identify_word(line: str, match) -> tuple[str, int]:
    start, end = match.span()
    while end < len(line) and not line[end].isspace():
        end += 1
    if line[start].isspace():
        start += 1
    while start > 0 and not line[start - 1].isspace():
        start -= 1
    return line[start:end], end

# returns this chapter's eaf words (start, end, value) in time order, and a map from each word to the indices of its occurrences
# cached so each eaf is only loaded once, the first time it's needed
@functools.cache
def load_eaf_words(chapter: int) -> tuple[list[tuple[int, int, str]], dict[str, list[int]]]:
    eaf = pympi.Elan.Eaf(f'aligned_audios/chapter{chapter}.eaf')
    annotations = sorted(eaf.get_annotation_data_for_tier("Word"))
    occurrences = {}
    for i, (_, _, value) in enumerate(annotations):
        occurrences.setdefault(value, []).append(i)
    return annotations, occurrences

# replaces each class letter in the regex with its pattern, leaving escaped characters (like \S)
# and anything inside [...] untouched
def expand_classes(regex: str) -> str:
    replacements = {letter: pattern for _, letter, _, pattern in CLASSES}
    out = []
    escaped = in_brackets = False
    for c in regex:
        if escaped:
            out.append(c)
            escaped = False
        elif c == "\\":
            out.append(c)
            escaped = True
        elif in_brackets:
            out.append(c)
            in_brackets = c != "]"
        elif c == "[":
            out.append(c)
            in_brackets = True
        else:
            out.append(replacements.get(c, c))
    return "".join(out)

# turns one space at the front or back of the regex into a word boundary, so " illi" matches words starting
# with illi and "illi " matches words ending with it, without the match running into the neighbouring word
def word_boundary_regex(regex: str) -> str:
    if regex.startswith(" "):
        regex = r"(?<!\S)" + regex[1:]
    if regex.endswith(" ") and not regex.endswith("\\ "):
        regex = regex[:-1] + r"(?!\S)"
    return regex

# yields each word in this line that contains a match
def matched_words(line: str, regex: str):
    regex = word_boundary_regex(regex)
    match = re.search(regex, line)
    while line != "" and match is not None:
        word, new_start = identify_word(line, match)
        yield word
        line = line[new_start:]
        match = re.search(regex, line)

# adds matches in this line to the found set, stopping once it holds limit words
def process_line(chapter: int, line_num: int, line: str, regex: str, found: list[FoundWord], exclude_propers: bool, allow_duplicates: bool, limit: int):
    for word in matched_words(line, regex):
        if len(found) >= limit:
            break
        if (allow_duplicates or word not in [foundword.word for foundword in found]) and (not exclude_propers or word[0].islower()):
            annotations, occurrences = load_eaf_words(chapter)
            # the nth time a word is found in this chapter's text is its nth occurrence in the eaf
            n = sum(1 for foundword in found if foundword.word == word and foundword.chapter == chapter)
            indices = occurrences.get(word, [])
            if n < len(indices):
                i = indices[n]
                start, end, _ = annotations[i]
                before = " ".join(value for _, _, value in annotations[max(0, i - CONTEXT_WORDS):i])
                after = " ".join(value for _, _, value in annotations[i + 1:i + 1 + CONTEXT_WORDS])
                found_word = FoundWord(word, chapter, start, end, before, after, line_num)
                found.append(found_word)

# adds the set of matches in this chapter to found words, stopping once it holds limit words
def process_chapter(num: int, regex: str, exclude_propers: bool, allow_duplicates: bool, found_words: list[FoundWord], limit: int):
    if num in MISSING_CHAPTERS:
        return
    with open(f"stripped/chapter{num}.txt", "r", encoding="utf-8-sig") as f:
        line = f.readline()
        line_num = 0
        while (line != "" and len(found_words) < limit):
            process_line(num, line_num, line, regex, found_words, exclude_propers, allow_duplicates, limit)
            line = f.readline()
            line_num += 1

# returns the first limit matching words across every chapter
# should_stop is checked before each chapter, and ends the search early if it returns True
def find_words(regex: str, exclude_propers: bool, allow_duplicates: bool, limit: int, should_stop=lambda: False) -> list[FoundWord]:
    found_words = []
    for i in range(CHAPTER_START, CHAPTER_END + 1):
        if len(found_words) >= limit or should_stop():
            break
        process_chapter(i, regex, exclude_propers, allow_duplicates, found_words, limit)
    return found_words

# returns the matching words in each missing chapter (which have no eaf) that aren't already in found_words
def find_missing_chapter_words(regex: str, exclude_propers: bool, allow_duplicates: bool, found_words: list[FoundWord]) -> dict[int, list[str]]:
    seen = {foundword.word for foundword in found_words}
    missing_words = {}
    for num in MISSING_CHAPTERS:
        missing_words[num] = []
        with open(f"stripped/chapter{num}.txt", "r", encoding="utf-8-sig") as f:
            for line in f:
                for word in matched_words(line, regex):
                    if (allow_duplicates or word not in seen) and (not exclude_propers or word[0].islower()):
                        seen.add(word)
                        missing_words[num].append(word)
    return missing_words

# returns this chapter's raw text (with punctuation) as a list of lines, cached after the first read
@functools.cache
def load_raw_lines(chapter: int) -> list[str]:
    with open(f"raw/chapter{chapter}.txt", "r", encoding="utf-8-sig") as f:
        return [line.strip() for line in f]

# returns the raw line this word was found on, plus the lines before and after it if they aren't blank,
# as (text, is_found_line) pairs
def full_context(word: FoundWord) -> list[tuple[str, bool]]:
    lines = load_raw_lines(word.chapter)
    context = []
    for i in (word.line - 1, word.line, word.line + 1):
        if 0 <= i < len(lines) and (i == word.line or lines[i] != ""):
            context.append((lines[i], i == word.line))
    return context

# a regex matching this stripped word in raw text, allowing punctuation inside it (l'ayet for layet, porta-lei for portalei)
def raw_word_regex(word: str) -> str:
    return r"[^\w\s]*".join(re.escape(c) for c in word)

# finds the part of the raw text shown on the word screen (the words before, the word, the words after),
# returning its (start, end) in text, or None
# the found word has to be inside found_range, the span of the line it was found on
# the eaf words don't always match the raw text (numbers are spelled differently, for one), so if the whole
# phrase isn't there, context words are dropped from the ends until it is, down to just the word itself
def shown_span(text: str, found_range: tuple[int, int], word: FoundWord) -> tuple[int, int] | None:
    before, after = word.before.split(), word.after.split()
    options = sorted(((b, a) for b in range(len(before) + 1) for a in range(len(after) + 1)),
                     key=lambda option: (-(option[0] + option[1]), abs(option[0] - option[1])))
    for b, a in options:
        parts = [raw_word_regex(w) for w in before[len(before) - b:]]
        parts.append(f"(?P<word>{raw_word_regex(word.word)})")
        parts += [raw_word_regex(w) for w in after[:a]]
        regex = r"(?<!\w)" + r"\W+".join(parts) + r"(?!\w)"
        for match in re.finditer(regex, text, re.IGNORECASE):
            if found_range[0] <= match.start("word") < found_range[1]:
                return match.span()
    return None

# compiles g2p.foma into a binary at out_path and loads it
def load_g2p(out_path: str) -> FST:
    subprocess.run(["foma", "-e", "source g2p.foma", "-e", f"save stack {out_path}", "-e", "quit"],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    return FST.load(out_path)

# predicts each word's pronunciations by applying it down along with the word before and after it,
# then taking the middle word back out of each output
# if an output doesn't split back into the same number of words, falls back to the word on its own
def predict(words: list[FoundWord], g2p: FST) -> list[list[str]]:
    predictions = []
    for word in words:
        before, after = word.before.split()[-1:], word.after.split()[:1]
        phrase = " ".join(before + [word.word] + after).lower()
        length = len(phrase.split(" "))
        found = []
        for out in apply_down(g2p, phrase):
            parts = out.split(" ")
            found.append(parts[len(before)] if len(parts) == length else None)
        if None in found:
            found = apply_down(g2p, word.word.lower())
        # keep each prediction once, in the order foma gave them
        predictions.append(list(dict.fromkeys(found)))
    return predictions

# trims the chapter audio to this word, padded by buffer seconds on each side, and saves it to out_path
def extract_clip(word: FoundWord, buffer: float, out_path: str):
    start = max(0, word.start / 1000 - buffer)
    end = word.end / 1000 + buffer
    subprocess.run(["ffmpeg", "-loglevel", "quiet", "-y", "-ss", str(start), "-t", str(end - start),
                    "-i", f"audios/chapter{word.chapter}.mp3", out_path], check=True)

class App(tk.Tk):
    def __init__(self, regex: str, exclude_propers: bool, allow_duplicates: bool, buffer: float, limit: int, text_only: bool, allow_classes: bool):
        super().__init__()
        self.title("Find tokens")
        # always give the window a position, centred on the mouse so it opens on the monitor in use:
        # left to itself, WSLg can place new windows far off screen
        pointer_x, pointer_y = self.winfo_pointerxy()
        x = min(max(0, pointer_x - HOME_WIDTH // 2), self.winfo_screenwidth() - HOME_WIDTH)
        y = min(max(0, pointer_y - HOME_HEIGHT // 2), self.winfo_screenheight() - HOME_HEIGHT)
        self.geometry(f"{HOME_WIDTH}x{HOME_HEIGHT}+{x}+{y}")
        self.found_words = []
        self.index = 0
        self.buffer = buffer
        self.clips = []
        self.tmpdir = None
        self.player = None
        self.cancelled = False
        self.missing_words = {}
        self.text_only = False
        self.predictions = []
        # g2p.foma is compiled once here, so edits to it need the app restarted; None if it couldn't be compiled
        with tempfile.TemporaryDirectory() as foma_dir:
            try:
                self.g2p = load_g2p(os.path.join(foma_dir, "g2p.fomabin"))
            except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
                self.g2p = None
        self.home =self.build_home(regex, exclude_propers, allow_duplicates, buffer, limit, text_only, allow_classes)
        self.word_screen = self.build_word_screen()
        self.home.pack(fill="both", expand=True)
        self.fit_home()
        self.bind("<space>", lambda e: self.hotkey(self.play_button))
        # enter runs the search from the home screen, even while typing in a field
        self.bind("<Return>", lambda e: self.enter_run())
        self.bind("<KP_Enter>", lambda e: self.enter_run())
        self.bind("<Tab>", lambda e: self.hotkey(self.next_button))
        self.bind("<Shift-Tab>", lambda e: self.hotkey(self.prev_button))
        self.bind("<ISO_Left_Tab>", lambda e: self.hotkey(self.prev_button))
        self.bind("<Escape>", lambda e: self.hotkey(self.finish_button))

    def build_home(self, regex: str, exclude_propers: bool, allow_duplicates: bool, buffer: float, limit: int, text_only: bool, allow_classes: bool) -> tk.Frame:
        frame = tk.Frame(self, padx=20, pady=20)
        self.regex_var = tk.StringVar(value=regex)
        self.include_propers_var = tk.BooleanVar(value=not exclude_propers)
        self.duplicates_var = tk.BooleanVar(value=allow_duplicates)
        self.text_only_var = tk.BooleanVar(value=text_only)
        self.classes_var = tk.BooleanVar(value=allow_classes)
        self.buffer_var = tk.StringVar(value=str(buffer))
        self.limit_var = tk.StringVar(value=str(limit))
        tk.Label(frame, text="Regex").grid(row=0, column=0, sticky="w")
        tk.Entry(frame, textvariable=self.regex_var, width=30).grid(row=0, column=1, pady=5)
        tk.Label(frame, text="Buffer (seconds)").grid(row=1, column=0, sticky="w")
        tk.Entry(frame, textvariable=self.buffer_var, width=30).grid(row=1, column=1, pady=5)
        tk.Label(frame, text="Max matches").grid(row=2, column=0, sticky="w")
        tk.Entry(frame, textvariable=self.limit_var, width=30).grid(row=2, column=1, pady=5)
        tk.Label(frame, text="Include proper nouns").grid(row=3, column=0, sticky="w")
        tk.Checkbutton(frame, variable=self.include_propers_var, takefocus=0).grid(row=3, column=1, sticky="w", pady=5)
        tk.Label(frame, text="Include duplicates").grid(row=4, column=0, sticky="w")
        tk.Checkbutton(frame, variable=self.duplicates_var, takefocus=0).grid(row=4, column=1, sticky="w", pady=5)
        tk.Label(frame, text="Text only").grid(row=5, column=0, sticky="w")
        tk.Checkbutton(frame, variable=self.text_only_var, takefocus=0).grid(row=5, column=1, sticky="w", pady=5)
        tk.Label(frame, text="Allow classes").grid(row=6, column=0, sticky="w")
        tk.Checkbutton(frame, variable=self.classes_var, takefocus=0, command=lambda: (self.update_classes(), self.fit_home())).grid(
            row=6, column=1, sticky="w", pady=5)
        # the class table sits to the right of the options, its header level with Regex: "Classes" over the
        # names and "Expand" over the letters, which shows or hides the last two columns (what each class
        # allows, and a button copying its regex)
        self.classes_table = tk.Frame(frame)
        self.classes_table.grid(row=0, column=2, rowspan=8, sticky="nw", padx=(20, 0), pady=5)
        tk.Label(self.classes_table, text="Classes", font=font.Font(weight="bold"), padx=0).grid(
            row=0, column=0, sticky="w", padx=(0, 12))
        self.classes_toggle = tk.Label(self.classes_table, text="Expand ▸", cursor="hand2", padx=0)
        self.classes_toggle.grid(row=0, column=1, sticky="w", padx=(0, 12))
        self.classes_toggle.bind("<Button-1>", lambda e: self.toggle_classes())
        self.classes_expanded = False
        self.classes_extra = []  # the widgets shown only when expanded
        small = font.Font(size=8)
        for i, (name, letter, allowed, pattern) in enumerate(CLASSES, start=1):
            tk.Label(self.classes_table, text=name, padx=0, pady=0).grid(row=i, column=0, sticky="w")
            tk.Label(self.classes_table, text=letter, padx=0, pady=0).grid(row=i, column=1, sticky="w")
            allowed_label = tk.Label(self.classes_table, text=allowed, padx=0, pady=0, justify="left", wraplength=360)
            allowed_label.grid(row=i, column=2, sticky="w", padx=(0, 12))
            copy_button = tk.Button(self.classes_table, text="Copy Regex", font=small, padx=4, pady=0, width=10, takefocus=0)
            copy_button.config(command=lambda button=copy_button, pattern=pattern: self.copy_regex(button, pattern))
            copy_button.grid(row=i, column=3, sticky="w", pady=1)
            self.classes_extra += [allowed_label, copy_button]
        for widget in self.classes_extra:
            widget.grid_remove()
        # show the table straight away if Allow classes starts out checked
        self.update_classes()
        # clicking outside the fields takes focus out of them
        frame.bind("<Button-1>", lambda e: frame.focus_set())
        buttons = tk.Frame(frame)
        buttons.grid(row=8, column=0, columnspan=2, pady=15)
        self.run_button = tk.Button(buttons, text="Run", command=self.run)
        self.run_button.pack(side="left")
        self.cancel_button = tk.Button(buttons, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_button.pack(side="left", padx=5)
        self.progress = ttk.Progressbar(frame, length=300)
        self.progress.grid(row=9, column=0, columnspan=2)
        self.progress.grid_remove()
        self.status_label = tk.Label(frame)
        self.status_label.grid(row=10, column=0, columnspan=2)
        return frame

    # shows the class table only while "Allow classes" is checked, folding it back up when it's unchecked
    def update_classes(self):
        if self.classes_var.get():
            self.classes_table.grid()
        else:
            self.classes_table.grid_remove()
            if self.classes_expanded:
                self.toggle_classes()

    # shows or hides the allowed strings and Copy Regex buttons
    def toggle_classes(self):
        self.classes_expanded = not self.classes_expanded
        self.classes_toggle.config(text="Expand ▾" if self.classes_expanded else "Expand ▸")
        for widget in self.classes_extra:
            if self.classes_expanded:
                widget.grid()
            else:
                widget.grid_remove()
        self.fit_home()

    # copies a class's regex to the clipboard, briefly showing "Copied" on its button
    def copy_regex(self, button: tk.Button, pattern: str):
        self.copy_text(pattern)
        button.config(text="Copied")
        button.after(800, lambda: button.winfo_exists() and button.config(text="Copy Regex"))

    # makes the window big enough for everything on the home screen, but no smaller than its usual size,
    # so it grows when the class table is expanded and shrinks back when it's folded up
    def fit_home(self):
        self.update_idletasks()
        width = max(HOME_WIDTH, self.home.winfo_reqwidth())
        self.geometry(f"{width}x{max(HOME_HEIGHT, self.home.winfo_reqheight())}")

    def build_word_screen(self) -> tk.Frame:
        frame = tk.Frame(self, padx=20, pady=20)
        nav = tk.Frame(frame)
        nav.pack(side="bottom", fill="x")
        self.prev_button = tk.Button(nav, text="Previous", command=lambda: self.move(-1))
        self.prev_button.pack(side="left")
        self.next_button = tk.Button(nav, text="Next", command=lambda: self.move(1))
        self.next_button.pack(side="left", padx=5)
        self.finish_button = tk.Button(nav, text="Finish", command=self.finish)
        self.finish_button.pack(side="right")
        self.copy_button = tk.Button(nav, text="Copy", command=self.copy_list)

        # first screen, listing every found word, one per line
        self.list_content = tk.Frame(frame)
        tk.Label(self.list_content, text="List of Found Words",
                 font=font.Font(size=13, weight="bold")).pack(pady=(0, 10))
        list_box = tk.Frame(self.list_content)
        list_box.pack(fill="both", expand=True, pady=(0, 10))
        scrollbar = tk.Scrollbar(list_box)
        scrollbar.pack(side="right", fill="y")
        self.list_text = tk.Text(list_box, wrap="none", height=8, takefocus=0, yscrollcommand=scrollbar.set)
        self.list_text.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=self.list_text.yview)

        self.word_content = tk.Frame(frame)
        word_row = tk.Frame(self.word_content)
        word_row.pack(expand=True)
        normal, bold = font.Font(size=16), font.Font(size=16, weight="bold")
        self.before_label = tk.Label(word_row, font=normal)
        self.before_label.pack(side="left")
        self.word_label = tk.Label(word_row, font=bold, cursor="hand2")
        # clicking the word copies it
        self.word_label.bind("<Button-1>", lambda e: self.copy_text(self.word_label.cget("text")))
        self.word_label.pack(side="left", padx=5)
        self.after_label = tk.Label(word_row, font=normal)
        self.after_label.pack(side="left")
        # predictions from g2p.foma, each one copied to the clipboard when clicked
        self.predictions_row = tk.Frame(self.word_content)
        self.predictions_row.pack()
        # hovering shows the raw lines around the word in a popup
        underlined = font.nametofont("TkDefaultFont").copy()
        underlined.configure(underline=True)
        self.context_label = tk.Label(self.word_content, text="Full Context", font=underlined)
        self.context_label.pack()
        # clicking it pins the popup open until somewhere outside the popup is clicked
        self.context_label.bind("<Enter>", lambda e: self.context_popup is None and self.show_context())
        self.context_label.bind("<Leave>", lambda e: self.context_pinned or self.hide_context())
        self.context_label.bind("<Button-1>", lambda e: self.click_context())
        self.bind_all("<Button-1>", self.click_anywhere, add="+")
        # ctrl+a selects everything in a field, instead of Tk's default of moving to the start of the line
        self.bind_class("Entry", "<Control-a>", self.select_all)
        self.bind_class("Entry", "<Control-A>", self.select_all)
        self.context_popup = None
        self.context_pinned = False
        self.info_label = tk.Label(self.word_content)
        self.info_label.pack()
        self.play_button = tk.Button(self.word_content, text="▶ Play", command=self.play)
        self.play_button.pack(pady=10)

        # final screen, listing extra matches in the chapters with no eaf
        self.missing_content = tk.Frame(frame)
        tk.Label(self.missing_content, text="Extra matches in chapters without alignments",
                 font=font.Font(size=13, weight="bold")).pack(pady=(0, 10))
        self.missing_text = tk.Text(self.missing_content, wrap="word", height=8, takefocus=0,
                                    relief="flat", background=frame.cget("background"))
        self.missing_text.tag_config("chapter", font=font.Font(weight="bold"))
        self.missing_text.pack(fill="both", expand=True)
        return frame

    def run(self):
        regex = self.regex_var.get()
        if self.classes_var.get():
            regex = expand_classes(regex)
        try:
            re.compile(regex)
        except re.error as e:
            messagebox.showerror("Invalid regex", str(e))
            return
        try:
            self.buffer = float(self.buffer_var.get())
        except ValueError:
            messagebox.showerror("Invalid buffer", "Buffer must be a number of seconds")
            return
        try:
            limit = int(self.limit_var.get())
            if limit < 1:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid max matches", "Max matches must be a whole number above 0")
            return
        self.cancelled = False
        self.run_button.config(state="disabled")
        self.cancel_button.config(state="normal")
        self.config(cursor="watch")
        self.status_label.config(text="Searching...")
        exclude_propers = not self.include_propers_var.get()
        self.found_words = find_words(regex, exclude_propers, self.duplicates_var.get(), limit, self.poll_cancel)
        if not self.cancelled:
            self.missing_words = find_missing_chapter_words(regex, exclude_propers, self.duplicates_var.get(), self.found_words)
        self.config(cursor="")
        # in text only mode no audio is cut, so every word has no clip and play stays disabled
        self.text_only = self.text_only_var.get()
        self.clips = [None] * len(self.found_words)
        if self.found_words and not self.cancelled and not self.text_only:
            self.load_clips()
        if self.found_words and not self.cancelled:
            self.load_predictions()
        self.status_label.config(text="Cancelled" if self.cancelled else "")
        self.cancel_button.config(state="disabled")
        self.run_button.config(state="normal")
        if self.cancelled:
            return
        if not self.found_words and not any(self.missing_words.values()):
            messagebox.showinfo("No results", "No words found")
            return
        self.index = -1
        self.home.pack_forget()
        self.word_screen.pack(fill="both", expand=True)
        self.word_screen.focus_set()
        self.show_word()

    # lets the window handle clicks mid-search, and reports whether cancel was pressed
    def poll_cancel(self) -> bool:
        self.update()
        return self.cancelled

    def cancel(self):
        self.cancelled = True

    # cuts every found word's clip into a temp folder, updating the progress bar as it goes
    def load_clips(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.clips = []
        self.progress.config(maximum=len(self.found_words), value=0)
        self.progress.grid()
        for i, word in enumerate(self.found_words):
            self.status_label.config(text=f"Loading audio {i + 1} / {len(self.found_words)}")
            self.update()
            if self.cancelled:
                break
            path = os.path.join(self.tmpdir.name, f"{i}.wav")
            try:
                extract_clip(word, self.buffer, path)
                self.clips.append(path)
            except (subprocess.CalledProcessError, FileNotFoundError):
                self.clips.append(None)
            self.progress.config(value=i + 1)
        self.progress.grid_remove()

    # runs every found word through the compiled g2p.foma
    # self.predictions is None if foma couldn't be compiled at startup
    def load_predictions(self):
        self.status_label.config(text="Getting predictions...")
        self.update()
        self.predictions = None if self.g2p is None else predict(self.found_words, self.g2p)

    def show_predictions(self):
        for child in self.predictions_row.winfo_children():
            child.destroy()
        tk.Label(self.predictions_row, text="Predictions: ").pack(side="left")
        if self.predictions is None:
            tk.Label(self.predictions_row, text="unavailable (couldn't run foma)").pack(side="left")
            return
        predictions = self.predictions[self.index]
        if not predictions:
            tk.Label(self.predictions_row, text="none").pack(side="left")
        for i, prediction in enumerate(predictions):
            if i > 0:
                tk.Label(self.predictions_row, text=",").pack(side="left", padx=(0, 4))
            label = tk.Label(self.predictions_row, text=prediction, fg="blue", cursor="hand2", padx=0)
            label.bind("<Button-1>", lambda e, text=prediction, label=label: self.copy_prediction(text, label))
            label.pack(side="left")

    # opens a popup under the Full Context text with the raw lines around the current word, the line it was
    # found on in black and the ones around it in grey, with the part shown on the word screen in bold
    def show_context(self):
        self.hide_context()
        if not 0 <= self.index < len(self.found_words):
            return
        word = self.found_words[self.index]
        # measure the wrapped text first, in a text box tucked out of sight inside the main window, so the popup
        # window can be created at its final size and place (moving windows around off screen confuses WSLg)
        measure = self.context_text_box(self, word)
        width = measure.winfo_reqwidth()
        measure.place(x=-10000, y=0, width=width, height=self.winfo_screenheight())
        self.update_idletasks()
        measure.tk.call(measure._w, "sync")  # make sure every line has been measured
        frame_size = 2 * (int(measure.cget("borderwidth")) + int(measure.cget("pady")))
        height = measure.count("1.0", "end", "ypixels")[0] + frame_size
        measure.destroy()
        # keep the popup on screen
        x = min(self.context_label.winfo_rootx(), self.winfo_screenwidth() - width)
        y = self.context_label.winfo_rooty() + self.context_label.winfo_height() + 4
        if y + height > self.winfo_screenheight():
            y = max(0, self.context_label.winfo_rooty() - height - 4)
        self.context_popup = popup = tk.Toplevel(self)
        popup.overrideredirect(True)
        popup.geometry(f"{width}x{height}+{max(0, x)}+{y}")
        text_box = self.context_text_box(popup, word)
        text_box.pack(fill="both", expand=True)

    # a read-only text box holding the raw lines around this word, the line it was found on in black and the
    # ones around it in grey, with the part shown on the word screen in bold
    def context_text_box(self, parent: tk.Misc, word: FoundWord) -> tk.Text:
        default = font.nametofont("TkDefaultFont")
        text_box = tk.Text(parent, width=75, height=1, wrap="word", font=default, background="lightyellow",
                           relief="solid", borderwidth=1, highlightthickness=0, padx=8, pady=6, takefocus=0,
                           cursor="arrow")
        bold = default.copy()
        bold.configure(weight="bold")
        text_box.tag_config("line", font=default, spacing3=6)
        text_box.tag_config("around", foreground="grey40")
        text_box.tag_config("bold", font=bold)
        found_range = (0, 0)
        joined = ""
        for i, (line, is_found_line) in enumerate(full_context(word)):
            if i:
                text_box.insert("end", "\n", "line")
                joined += "\n"
            if is_found_line:
                found_range = (len(joined), len(joined) + len(line))
            text_box.insert("end", line, ("line",) if is_found_line else ("line", "around"))
            joined += line
        span = shown_span(joined, found_range, word)
        if span is not None:
            text_box.tag_add("bold", f"1.0 + {span[0]} chars", f"1.0 + {span[1]} chars")
        text_box.config(state="disabled")
        return text_box

    def hide_context(self):
        self.context_pinned = False
        if self.context_popup is not None:
            self.context_popup.destroy()
            self.context_popup = None

    def select_all(self, event):
        event.widget.select_range(0, "end")
        event.widget.icursor("end")
        return "break"

    # clicking Full Context pins the popup open, or closes it if it's already pinned
    def click_context(self):
        if self.context_pinned:
            self.hide_context()
            return
        if self.context_popup is None:
            self.show_context()
        self.context_pinned = self.context_popup is not None
        # the click brings the main window to the front, so put the popup back on top of it
        if self.context_pinned:
            self.after(1, lambda: self.context_popup is not None and self.context_popup.lift())

    # a click anywhere except the popup or Full Context closes a pinned popup
    def click_anywhere(self, event):
        if not self.context_pinned or self.context_popup is None:
            return
        widget = str(event.widget)
        if widget == str(self.context_label) or widget.startswith(str(self.context_popup)):
            return
        self.hide_context()

    def copy_text(self, text: str):
        self.clipboard_clear()
        self.clipboard_append(text)

    # copies a prediction to the clipboard, flashing it green to show it was copied
    def copy_prediction(self, text: str, label: tk.Label):
        self.clipboard_clear()
        self.clipboard_append(text)
        label.config(fg="green")
        label.after(500, lambda: label.winfo_exists() and label.config(fg="blue"))

    # shows the found words list before the first word (index -1), the word screen for the current index,
    # or the missing chapters screen after the last word
    def show_word(self):
        self.stop()
        self.hide_context()
        self.prev_button.config(state="normal" if self.index > -1 else "disabled")
        self.next_button.config(state="normal" if self.index < len(self.found_words) else "disabled")
        if self.index == -1:
            self.show_list()
            return
        self.list_content.pack_forget()
        self.copy_button.pack_forget()
        if self.index == len(self.found_words):
            self.show_missing()
            return
        self.missing_content.pack_forget()
        self.word_content.pack(fill="both", expand=True)
        word = self.found_words[self.index]
        clip = self.clips[self.index]
        self.before_label.config(text=f"... {word.before}")
        self.word_label.config(text=word.word)
        self.after_label.config(text=f"{word.after} ...")
        info = f"Chapter {word.chapter}  ·  {self.index + 1} / {len(self.found_words)}"
        self.info_label.config(text=info if clip or self.text_only else info + "  ·  audio unavailable")
        self.play_button.config(state="normal" if clip else "disabled")
        self.show_predictions()

    def found_words_text(self) -> str:
        return "\n".join(foundword.word for foundword in self.found_words)

    def show_list(self):
        self.word_content.pack_forget()
        self.missing_content.pack_forget()
        self.list_content.pack(fill="both", expand=True)
        self.copy_button.pack(side="right", padx=5)
        self.list_text.config(state="normal")
        self.list_text.delete("1.0", "end")
        self.list_text.insert("end", self.found_words_text())
        self.list_text.config(state="disabled")
        self.list_text.yview_moveto(0)

    # copies the found words to the clipboard, one per line
    def copy_list(self):
        self.clipboard_clear()
        self.clipboard_append(self.found_words_text())

    def show_missing(self):
        self.word_content.pack_forget()
        self.missing_content.pack(fill="both", expand=True)
        self.missing_text.config(state="normal")
        self.missing_text.delete("1.0", "end")
        for num, words in self.missing_words.items():
            self.missing_text.insert("end", f"Chapter {num}: ", "chapter")
            self.missing_text.insert("end", (", ".join(words) if words else "no extra matches") + "\n")
        self.missing_text.config(state="disabled")

    # presses this button from its hotkey if its screen is showing and no field is being typed in,
    # stopping the key from doing anything else
    def hotkey(self, button: tk.Button):
        if button.winfo_ismapped() and not isinstance(self.focus_get(), tk.Entry):
            button.invoke()
            return "break"

    # presses run if the home screen is showing, whether or not a field has focus
    def enter_run(self):
        if self.run_button.winfo_ismapped() and str(self.run_button.cget("state")) == "normal":
            self.run_button.invoke()
            return "break"

    def move(self, step: int):
        self.index += step
        self.show_word()

    def play(self):
        self.stop()
        self.player = subprocess.Popen(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", self.clips[self.index]],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # stops any clip that is still playing
    def stop(self):
        if self.player is not None:
            self.player.terminate()
            self.player = None

    def finish(self):
        self.stop()
        self.hide_context()
        self.word_screen.pack_forget()
        self.home.pack(fill="both", expand=True)

def main(regex: str, exclude_propers: bool, allow_duplicates: bool, buffer: float, limit: int, text_only: bool, allow_classes: bool):
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    App(regex, exclude_propers, allow_duplicates, buffer, limit, text_only, allow_classes).mainloop()

if __name__ == "__main__":
    regex = r'[^aeouàâäéèì]illi'
    exclude_propers = True
    allow_duplicates = False
    buffer = 0.5
    limit = 50
    text_only = False
    allow_classes = True
    main(regex, exclude_propers, allow_duplicates, buffer, limit, text_only, allow_classes)
