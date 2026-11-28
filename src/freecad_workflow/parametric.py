"""Parametric Spreadsheet specification and FreeCAD Python code generator."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ALIAS_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class ParameterEntry:
    """Single spreadsheet parameter row with alias, numeric/formula value, unit, and note."""

    alias: str
    value: float | int | str
    unit: str = "mm"
    description: str = ""

    def validate(self) -> None:
        if not ALIAS_PATTERN.match(self.alias):
            raise ValueError(
                f"Invalid spreadsheet alias {self.alias!r}: must match {ALIAS_PATTERN.pattern}"
            )
        if isinstance(self.value, bool):
            raise ValueError(f"Parameter {self.alias!r} value cannot be bool")

    def cell_expression(self) -> str:
        """Format value for FreeCAD Spreadsheet::Sheet.set()."""
        if isinstance(self.value, str):
            text = self.value.strip()
            if text.startswith("="):
                return text
            return text
        if self.unit:
            return f"{self.value} {self.unit}"
        return str(self.value)


@dataclass
class ParameterTable:
    """Git-tracked parameter table mapped to a FreeCAD Spreadsheet object."""

    sheet_name: str
    parameters: list[ParameterEntry]
    model_name: str = ""

    def validate(self) -> None:
        if not ALIAS_PATTERN.match(self.sheet_name):
            raise ValueError(f"Invalid sheet_name {self.sheet_name!r}")
        seen: set[str] = set()
        for entry in self.parameters:
            entry.validate()
            if entry.alias in seen:
                raise ValueError(f"Duplicate parameter alias: {entry.alias!r}")
            seen.add(entry.alias)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ParameterTable":
        sheet_name = str(payload.get("sheet_name", "Params"))
        model_name = str(payload.get("model_name", ""))
        raw_params = payload.get("parameters", [])
        entries = [
            ParameterEntry(
                alias=str(item["alias"]),
                value=item["value"],
                unit=str(item.get("unit", "mm")),
                description=str(item.get("description", "")),
            )
            for item in raw_params
        ]
        table = cls(sheet_name=sheet_name, parameters=entries, model_name=model_name)
        table.validate()
        return table

    @classmethod
    def load(cls, path: str | Path) -> "ParameterTable":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "sheet_name": self.sheet_name,
            "parameters": [
                {
                    "alias": p.alias,
                    "value": p.value,
                    "unit": p.unit,
                    "description": p.description,
                }
                for p in self.parameters
            ],
        }

    def save(self, path: str | Path) -> None:
        self.validate()
        Path(path).write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def to_freecad_snippet(self, doc_var: str = "doc") -> str:
        """Generate FreeCAD Python code that creates/updates the Spreadsheet and sets aliases."""
        self.validate()
        lines = [
            f"sheet = {doc_var}.getObject({self.sheet_name!r})",
            "if sheet is None:",
            f"    sheet = {doc_var}.addObject('Spreadsheet::Sheet', {self.sheet_name!r})",
            "sheet.set('A1', 'Alias')",
            "sheet.set('B1', 'Value')",
            "sheet.set('C1', 'Unit')",
            "sheet.set('D1', 'Description')",
        ]
        for idx, entry in enumerate(self.parameters, start=2):
            expr = entry.cell_expression()
            lines.append(f"sheet.set('A{idx}', {entry.alias!r})")
            lines.append(f"sheet.set('B{idx}', {expr!r})")
            lines.append(f"sheet.setAlias('B{idx}', {entry.alias!r})")
            lines.append(f"sheet.set('C{idx}', {entry.unit!r})")
            lines.append(f"sheet.set('D{idx}', {entry.description!r})")
        lines.append(f"{doc_var}.recompute()")
        return "\n".join(lines)
