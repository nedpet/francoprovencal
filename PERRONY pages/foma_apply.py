# a fixed apply_down for the foma Python package
# the package's own FST.apply_down hands foma a temporary copy of the word that Python can free while foma still
# reads from it for the later outputs, so characters the fst doesn't know (like ú) can come out garbled, cut off
# or as invalid UTF-8 in every output after the first; this keeps the word alive until every output has been read

from ctypes import c_char_p, c_void_p
import foma
from foma import FST

# applies a word down through the fst, returning every output
def apply_down(fst: FST, word: str) -> list[str]:
    word_buffer = c_char_p(word.encode("utf-8"))
    handle = c_void_p(foma.foma_apply_init(fst.fsthandle))
    outputs = []
    output = foma.foma_apply_down(handle, word_buffer)
    while output is not None:
        outputs.append(output.decode("utf-8"))
        output = foma.foma_apply_down(handle, None)
    foma.foma_apply_clear(handle)
    return outputs
