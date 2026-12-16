"""Include the fixed-paper residual fixture in normal Reference discovery."""

from reproduction.paper_trace import test_residual


def load_tests(loader, standard_tests, pattern):
    standard_tests.addTests(loader.loadTestsFromModule(test_residual))
    return standard_tests
