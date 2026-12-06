from main import project_to_open


def test_no_argument_opens_no_project():
    assert project_to_open(["stemgraph.exe"]) is None


def test_first_argument_is_the_project_to_open():
    assert project_to_open(["stemgraph.exe", r"C:\Music\song.sgp"]) == r"C:\Music\song.sgp"
