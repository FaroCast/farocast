"""A to-do list in one file."""
import pathlib
import sys

FILE = pathlib.Path("tasks.txt")


def add(task):
    with FILE.open("a") as f:
        f.write(task + "\n")
    print("added:", task)


def show():
    for number, task in enumerate(FILE.read_text().splitlines(), 1):
        print(f"{number}. {task}")


if __name__ == "__main__":
    if sys.argv[1] == "add":
        add(" ".join(sys.argv[2:]))
    else:
        show()
