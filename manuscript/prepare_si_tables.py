"""Prepare the SI transfer table using the paper's model names."""
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAMES = {"c34": "Checkpoint 2", "c35": "Checkpoint 3", "c36": "LLM-mW"}


def main():
    source = HERE / "generated" / "transfer.tex"
    output = source.parent / "si" / source.name
    output.parent.mkdir(exist_ok=True)
    text = re.sub(r"\b(c3[456])\b", lambda match: NAMES[match.group(1)], source.read_text())
    # Density RMSE in mg cm^-3, as in the lineage table.
    text = text.replace("Density RMSE (g cm$^{-3}$)", "Density RMSE (mg cm$^{-3}$)")
    text = re.sub(r"& 0\.00(\d)(\d\d) &", r"& \1.\2 &", text)
    output.write_text(text)
    print(output)


if __name__ == "__main__":
    main()
