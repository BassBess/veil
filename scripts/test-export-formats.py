"""Run required document fixture suites from engines/python with PYTHONPATH=."""
import argparse
import sys
import unittest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("base", "pdf-layout"))
    args = parser.parse_args()
    patterns = (("test_docx_export.py", "test_native_format_export.py", "test_document_compatibility.py")
                if args.suite == "base" else ("test_pdf_layout_export.py", "test_pdf_compatibility.py"))
    suite = unittest.TestSuite(unittest.TestLoader().discover("tests", pattern=pattern) for pattern in patterns)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    minimum = 33 if args.suite == "base" else 49
    if result.testsRun < minimum or result.skipped:
        print(f"{args.suite} requires at least {minimum} executed cases and zero skips.", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
