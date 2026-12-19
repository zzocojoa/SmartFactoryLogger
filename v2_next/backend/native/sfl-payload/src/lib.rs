use pyo3::exceptions::{PyOverflowError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyList, PyString, PyTuple};
use pyo3::{ffi, wrap_pyfunction};

fn accumulate(total: &mut usize, amount: usize) -> PyResult<()> {
    *total = total
        .checked_add(amount)
        .ok_or_else(|| PyOverflowError::new_err("Payload size exceeds the native size range"))?;
    Ok(())
}

fn visit_code_points(
    value: &Bound<'_, PyAny>,
    mut visit: impl FnMut(u32) -> PyResult<bool>,
) -> PyResult<usize> {
    if !value.is_exact_instance_of::<PyString>() {
        return Err(PyTypeError::new_err("Expected an exact str"));
    }
    // Bound keeps the immutable CPython str alive while this thread is
    // attached. CPython exposes unpaired surrogates as integer code points.
    let length = unsafe { ffi::PyUnicode_GetLength(value.as_ptr()) };
    if length < 0 {
        return Err(PyErr::fetch(value.py()));
    }
    for index in 0..length {
        // Every index is inside the same exact str whose length we checked.
        let code = unsafe { ffi::PyUnicode_ReadChar(value.as_ptr(), index) };
        if code == u32::MAX {
            return Err(PyErr::fetch(value.py()));
        }
        if !visit(code)? {
            break;
        }
    }
    Ok(length as usize)
}

fn json_escape_increment(code: u32) -> usize {
    match code {
        0x22 | 0x5c | 0x08..=0x0a | 0x0c..=0x0d => 1,
        0x00..=0x1f => 5,
        _ => 0,
    }
}

struct StringScan {
    characters: usize,
    bytes: usize,
    width: usize,
    surrogate: bool,
    ascii_extra: usize,
    quotes: usize,
    needs_quotes: bool,
}

impl StringScan {
    fn new(characters: usize) -> Self {
        Self {
            characters,
            bytes: 0,
            width: 1,
            surrogate: false,
            ascii_extra: 0,
            quotes: 0,
            needs_quotes: false,
        }
    }

    fn add_code_point(&mut self, code: u32) -> PyResult<()> {
        let (bytes, width, ascii_extra) = match code {
            0..=0x7e => (1, 1, 0),
            0x7f => (1, 1, 5),
            0x80..=0xff => (2, 1, 5),
            0x100..=0x7ff => (2, 2, 5),
            0x800..=0xffff => (3, 2, 5),
            _ => (4, 4, 11),
        };
        accumulate(&mut self.bytes, bytes)?;
        accumulate(&mut self.ascii_extra, ascii_extra)?;
        self.width = self.width.max(width);
        self.surrogate |= (0xd800..=0xdfff).contains(&code);

        if code == u32::from(b'"') {
            accumulate(&mut self.quotes, 1)?;
        }
        self.needs_quotes |= matches!(code, 0x22 | 0x2c | 0x0a | 0x0d);
        Ok(())
    }

    fn read(value: &Bound<'_, PyAny>) -> PyResult<Self> {
        let mut scan = Self::new(0);
        let characters = visit_code_points(value, |code| {
            scan.add_code_point(code)?;
            Ok(true)
        })?;
        scan.characters = characters;
        Ok(scan)
    }

    fn profile(&self) -> (usize, usize, bool, usize) {
        (self.bytes, self.width, self.surrogate, self.ascii_extra)
    }
}

struct CsvRecord {
    characters: usize,
    bytes: usize,
    width: usize,
}

impl CsvRecord {
    fn new() -> Self {
        Self { characters: 2, bytes: 2, width: 1 } // CRLF
    }

    fn add_field(&mut self, field: &StringScan, separator: bool) -> PyResult<()> {
        if field.surrogate {
            return Err(PyValueError::new_err("Unpaired surrogate in fact CSV output"));
        }
        let mut overhead = field.quotes;
        accumulate(&mut overhead, usize::from(separator))?;
        accumulate(&mut overhead, if field.needs_quotes { 2 } else { 0 })?;
        accumulate(&mut self.characters, field.characters)?;
        accumulate(&mut self.characters, overhead)?;
        accumulate(&mut self.bytes, field.bytes)?;
        accumulate(&mut self.bytes, overhead)?;
        self.width = self.width.max(field.width);
        Ok(())
    }

    fn sizes(&self) -> (usize, usize, usize) {
        (self.characters, self.bytes, self.width)
    }
}

#[pyfunction]
fn unicode_string_profile(value: &Bound<'_, PyAny>) -> PyResult<(usize, usize, bool, usize)> {
    Ok(StringScan::read(value)?.profile())
}

#[pyfunction]
fn string_storage_width(value: &Bound<'_, PyAny>) -> PyResult<usize> {
    let mut width = 1;
    visit_code_points(value, |code| {
        if code > 0xffff {
            width = 4;
            return Ok(false);
        }
        if code > 0xff {
            width = 2;
        }
        Ok(true)
    })?;
    Ok(width)
}

#[pyfunction]
fn json_string_escape_extra(value: &Bound<'_, PyAny>) -> PyResult<usize> {
    let mut extra = 2; // Surrounding quotes.
    if let Ok(text) = value.cast_exact::<PyString>() {
        // The exact immutable CPython str stays alive under Bound. An ASCII
        // str can lend its existing UTF-8 bytes without decoding non-ASCII.
        if unsafe { ffi::PyUnicode_IS_ASCII(text.as_ptr()) } != 0 {
            for byte in text.to_str()?.bytes() {
                accumulate(&mut extra, json_escape_increment(u32::from(byte)))?;
            }
            return Ok(extra);
        }
    }
    visit_code_points(value, |code| {
        accumulate(&mut extra, json_escape_increment(code))?;
        Ok(true)
    })?;
    Ok(extra)
}

fn exact_csv_sequence(values: &Bound<'_, PyAny>) -> bool {
    values.is_exact_instance_of::<PyTuple>() || values.is_exact_instance_of::<PyList>()
}

fn measure_csv<'py>(
    fields: impl Iterator<Item = PyResult<Bound<'py, PyAny>>>,
) -> PyResult<(usize, usize, usize)> {
    let mut record = CsvRecord::new();
    for (index, value) in fields.enumerate() {
        record.add_field(&StringScan::read(&value?)?, index != 0)?;
    }
    // The repository corrects the single-empty-field case before writing.
    Ok(record.sizes())
}

#[pyfunction]
fn csv_record_sizes(values: &Bound<'_, PyAny>) -> PyResult<(usize, usize, usize)> {
    if !exact_csv_sequence(values) {
        return Err(PyTypeError::new_err("Expected an exact list or tuple of str"));
    }
    measure_csv(values.try_iter()?)
}

#[pyfunction]
fn csv_record_sizes_if_exact(
    values: &Bound<'_, PyAny>,
) -> PyResult<Option<(usize, usize, usize)>> {
    if !exact_csv_sequence(values) {
        return Ok(None);
    }
    // Check shape and measure under the same GIL, including on mutable
    // lists. Built-in list/tuple iterators do not call user code when read.
    let fields = values.try_iter()?;
    for field in values.try_iter()? {
        if !field?.is_exact_instance_of::<PyString>() {
            return Ok(None);
        }
    }
    measure_csv(fields).map(Some)
}

#[pymodule]
fn sfl_payload_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(unicode_string_profile, module)?)?;
    module.add_function(wrap_pyfunction!(string_storage_width, module)?)?;
    module.add_function(wrap_pyfunction!(json_string_escape_extra, module)?)?;
    module.add_function(wrap_pyfunction!(csv_record_sizes, module)?)?;
    module.add_function(wrap_pyfunction!(csv_record_sizes_if_exact, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scan(codes: &[u32]) -> StringScan {
        let mut result = StringScan::new(codes.len());
        for &code in codes {
            result.add_code_point(code).unwrap();
        }
        result
    }

    #[test]
    fn unicode_widths_and_escape_counts_include_surrogates() {
        for (code, expected) in [
            (0x00, (1, 1, false, 0)),
            (0x7e, (1, 1, false, 0)),
            (0x7f, (1, 1, false, 5)),
            (0x80, (2, 1, false, 5)),
            (0xff, (2, 1, false, 5)),
            (0x100, (2, 2, false, 5)),
            (0x7ff, (2, 2, false, 5)),
            (0x800, (3, 2, false, 5)),
            (0xd7ff, (3, 2, false, 5)),
            (0xd800, (3, 2, true, 5)),
            (0xdfff, (3, 2, true, 5)),
            (0xe000, (3, 2, false, 5)),
            (0xffff, (3, 2, false, 5)),
            (0x10000, (4, 4, false, 11)),
            (0x10ffff, (4, 4, false, 11)),
        ] {
            assert_eq!(scan(&[code]).profile(), expected);
        }
        assert_eq!(scan(&[0x7f, 0xd800, 0x10000]).profile(), (8, 4, true, 21));
    }

    #[test]
    fn csv_counts_delimiters_quote_expansion_and_storage_width() {
        let mut record = CsvRecord::new();
        record.add_field(&scan(&[]), false).unwrap();
        assert_eq!(record.sizes(), (2, 2, 1));
        record.add_field(&scan(&[0x22, 0x2c, 0x10000]), true).unwrap();
        assert_eq!(record.sizes(), (9, 12, 4));
    }

    #[test]
    fn json_escapes_distinguish_short_controls_from_unicode_escapes() {
        for code in [0x08, 0x09, 0x0a, 0x0c, 0x0d, 0x22, 0x5c] {
            assert_eq!(json_escape_increment(code), 1);
        }
        for code in [0, 0x0b, 0x1f] {
            assert_eq!(json_escape_increment(code), 5);
        }
        for code in [0x20, 0x7f, 0xd800, 0x10000] {
            assert_eq!(json_escape_increment(code), 0);
        }
    }

    #[test]
    fn counters_check_overflow_before_mutating() {
        let mut maximum = usize::MAX;
        assert!(accumulate(&mut maximum, 1).is_err());
        assert_eq!(maximum, usize::MAX);
    }
}
