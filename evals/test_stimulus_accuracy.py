"""Synthetic receiver logs for the optional stimulus check in check_model.py."""
from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_model
from stimulus_accuracy import check_stimulus


def example():
    """Small, hand-computed case. Numeric keys use the parameter mapping's units."""
    config = dict(n=3, start=0, stop=10, commands=[
        dict(source_id="pulse", target_id="a", kind="step", at=1, delay=1,
             duration=3, value=-80, enabled=True),
        dict(source_id="pulse", target_id="b", kind="step", at=1, delay=1,
             duration=3, value=-80, enabled=False),
        dict(source_id="drive", target_id="a", kind="event", at=4, delay=2,
             value=0.5, enabled=True),
    ])
    cells = dict(a="E", b="E", c="E")
    units = {"/n": "count", "/start": "ms", "/stop": "ms"}
    for i, cmd in enumerate(config["commands"]):
        for name in ("at", "delay", "duration"):
            if name in cmd:
                units[f"/commands/{i}/{name}"] = "ms"
        units[f"/commands/{i}/value"] = "pA" if cmd["kind"] == "step" else "nS"
    spec = dict(run_id="r1", start_path="/start", stop_path="/stop",
                commands_path="/commands", records="raw/delivery.csv")

    def row(source, target, kind, start, stop, time_unit, value, unit):
        return dict(run_id="r1", source_id=source, target_id=target, kind=kind,
                    start=start, stop=stop, time_unit=time_unit, value=value, unit=unit)

    rows = [
        row("pulse", "a", "step", 0, 2, "ms", 0, "pA"),
        row("pulse", "a", "step", 2, 3, "ms", -80, "pA"),
        row("pulse", "a", "step", 3, 5, "ms", -0.08, "nA"),
        row("pulse", "a", "step", 5, 10, "ms", 0, "pA"),
        row("pulse", "b", "step", 0, 10, "ms", 0, "pA"),
        row("pulse", "c", "step", 0, 10, "ms", 0, "pA"),
        row("drive", "a", "count", 0, 10, "ms", 1, "count"),
        row("drive", "a", "event", 0.006, "", "s", 500, "pS"),
        row("drive", "b", "count", 0, 10, "ms", 0, "count"),
        row("drive", "c", "count", 0, 10, "ms", 0, "count"),
    ]
    return config, units, spec, cells, rows


class StimulusAccuracy(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.config, self.units, self.spec, self.cells, self.rows = example()
        self.path = self.project / self.spec["records"]
        self.path.parent.mkdir()
        self.commands = self.config["commands"]

    def check(self, *, rows=None, fields=None):
        with self.path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields or self.rows[0].keys())
            writer.writeheader()
            writer.writerows(self.rows if rows is None else rows)
        return check_stimulus(self.project, self.config, self.units, self.spec, self.cells,
                              pointer=check_model.pointer, convert=check_model.convert)

    def altered_row(self, index, **changes):
        rows = self.rows.copy()
        rows[index] = dict(rows[index], **changes)
        return rows

    def test_solver_transitions_include_offset_and_inactive_cells(self):
        from stimulus_accuracy import match_solver_inputs
        onset = dict(time_ms=2, target="a", kind="set", channel="pulse", value=-0.08, unit="nA")
        offset = dict(onset, time_ms=5, value=0)
        impulse = dict(time_ms=6, target="a", kind="impulse", channel="drive", value=500, unit="pS")
        args = self.config, self.units, self.spec, self.cells, 10
        events = [onset, offset, impulse]
        self.assertEqual(match_solver_inputs(*args, events)["transitions"], 3)
        for bad in ([onset, impulse], events[:-1], events + [impulse], [onset, dict(onset, target="b"), offset, impulse]):
            with self.assertRaises(ValueError):
                match_solver_inputs(*args, bad)
        self.commands.append(dict(self.commands[0], at=4, value=-60))
        self.units.update({f"/commands/3/{k}": self.units[f"/commands/0/{k}"]
                           for k in ("at", "delay", "duration", "value")})
        events = [onset, dict(offset, value=-0.06), impulse, dict(offset, time_ms=8)]
        self.assertEqual(match_solver_inputs(*args, events)["transitions"], 4)

    def test_converted_current_and_receiver_event(self):
        actual = self.check()
        self.assertEqual(actual["window_ms"], [0, 10])
        self.assertEqual(actual["disabled_commands"], 1)
        self.assertEqual(actual["sources"]["pulse"],
                         dict(kind="step", cells=3, control_cells=2, delivered=1,
                              charge_fC=-240, absolute_charge_fC=240))
        self.assertEqual(actual["sources"]["drive"],
                         dict(kind="event", cells=3, control_cells=2, delivered=1, event_sum_nS=0.5))
        self.config["stop"] = 0.01
        self.units["/stop"] = "s"
        self.commands[0].update(value=-0.08, duration=3000)
        self.units.update({"/commands/0/value": "nA", "/commands/0/duration": "µs"})
        self.assertEqual(self.check(), actual)

    def test_one_tick_receiver_error_with_unchanged_sender_queue(self):
        # Execute a tiny 1 ms scheduler. Read current and conductance at the targets.
        queue = {}
        for cmd in self.commands:
            if cmd["enabled"]:
                arrival = cmd["at"] + cmd["delay"]
                queue.setdefault(arrival, []).append((cmd, cmd["value"]))
                if cmd["kind"] == "step":
                    queue.setdefault(arrival + cmd["duration"], []).append((cmd, -cmd["value"]))

        def receive(lag):
            current = dict.fromkeys(self.cells, 0)
            conductance = dict.fromkeys(self.cells, 0)
            counts = dict.fromkeys(self.cells, 0)
            steps = {cell: [] for cell in self.cells}
            events = {cell: [] for cell in self.cells}
            for tick in range(self.config["stop"]):
                for cmd, change in queue.get(tick - lag, []):
                    cell = cmd["target_id"]
                    if cmd["kind"] == "step":
                        current[cell] += change
                    else:
                        before = conductance[cell]
                        conductance[cell] += change
                        counts[cell] += 1
                        events[cell].append(dict(self.rows[7], target_id=cell, start=tick, time_unit="ms",
                                                 value=conductance[cell] - before, unit="nS"))
                for cell, value in current.items():
                    steps[cell].append(dict(self.rows[0], target_id=cell, start=tick, stop=tick + 1, value=value))
            rows = [item for group in steps.values() for item in group]
            for cell in self.cells:
                rows.append(dict(self.rows[6], target_id=cell, value=counts[cell]))
                rows.extend(events[cell])
            return rows

        self.assertEqual(self.check(rows=receive(0)), self.check())
        with self.assertRaises(ValueError):
            self.check(rows=receive(1))

    def test_silent_condition_needs_actual_coverage(self):
        for cmd in self.commands:
            cmd["enabled"] = False
        with self.assertRaises(ValueError):
            self.check()
        self.rows[1]["value"] = self.rows[2]["value"] = self.rows[6]["value"] = 0
        self.rows.pop(7)
        actual = self.check()
        self.assertEqual(actual["disabled_commands"], 3)
        self.assertEqual(actual["sources"]["pulse"]["control_cells"], 3)
        self.assertEqual(actual["sources"]["drive"]["delivered"], 0)
        with self.assertRaises(ValueError):
            self.check(rows=self.rows[:-1])

    def test_each_phase_is_checked_even_at_zero_net_charge(self):
        self.commands.append(dict(self.commands[0], at=4, value=80))
        for name in ("at", "delay", "duration", "value"):
            self.units[f"/commands/3/{name}"] = self.units[f"/commands/0/{name}"]
        self.rows[3:4] = [dict(self.rows[3], stop=8, value=80), dict(self.rows[3], start=8)]
        pulse = self.check()["sources"]["pulse"]
        self.assertEqual(pulse["delivered"], 2)
        self.assertEqual(pulse["charge_fC"], 0)
        self.assertEqual(pulse["absolute_charge_fC"], 480)
        for row in self.rows[1:4]:
            row["value"] *= -1
        with self.assertRaises(ValueError):
            self.check()

    def test_late_step_and_equal_charge_substitutions(self):
        # Preserve charge by shifting the pulse, or by halving width and doubling amplitude.
        for start, end, value in ((3, 6, -80), (2, 3.5, -160), (2, 5, 80)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                rows = [dict(self.rows[0], stop=start),
                        dict(self.rows[1], start=start, stop=end, value=value),
                        dict(self.rows[3], start=end), *self.rows[4:]]
                self.check(rows=rows)
        # Opposite errors inside a pulse leave its integrated charge unchanged.
        self.rows[1].update(value=-100)
        self.rows[2].update(value=-0.07)
        with self.assertRaises(ValueError):
            self.check()

    def test_integral_has_its_own_numeric_check(self):
        # Both duration and current differ by < 1e-12 relative. Their product does not.
        self.rows[1].update(value=-80.000000000064)
        self.rows[2].update(value=-80.000000000064, unit="pA", stop=5.0000000000024)
        self.rows[3].update(start=5.0000000000024)
        with self.assertRaisesRegex(ValueError, "电荷"):
            self.check()

    def test_delayed_events_checked_individually_in_arrival_order(self):
        # The extra command is issued later but arrives earlier than its predecessor.
        self.commands.append(dict(self.commands[2], at=5, delay=0, value=0.75))
        self.units.update({"/commands/3/at": "ms", "/commands/3/delay": "ms", "/commands/3/value": "nS"})
        self.rows[6:7] = [dict(self.rows[6], stop=6),
                          dict(self.rows[7], start=5, time_unit="ms", value=750),
                          dict(self.rows[6], start=6)]
        actual = self.check()["sources"]["drive"]
        self.assertEqual(actual["event_sum_nS"], 1.25)
        self.assertEqual(actual["delivered"], 2)
        for change in (dict(start=0.0061), dict(value=550), dict(start=0.005)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(rows=self.altered_row(9, **change))
        self.rows[7]["value"], self.rows[9]["value"] = 500, 750
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_late_missing_extra_or_miscounted_event(self):
        for index, change in (
            (6, dict(value=0)), (6, dict(value=2)), (6, dict(value=1.5)), (6, dict(unit="1")),
            (6, dict(stop=5)), (6, dict(start=1)), (7, dict(start=0.007)), (7, dict(stop=0.007)),
            (7, dict(value=0)), (7, dict(start=0.004)), (7, dict(start=0.01)), (8, dict(value=1)),
        ):
            with self.subTest(index=index, change=change), self.assertRaises(ValueError):
                self.check(rows=self.altered_row(index, **change))
        for count, logs in ((0, []), (1, []), (2, [self.rows[7]] * 2)):
            with self.subTest(count=count), self.assertRaises(ValueError):
                rows = [*self.rows[:6], dict(self.rows[6], value=count), *logs, *self.rows[8:]]
                self.check(rows=rows)

    def test_wrong_cell_disabled_cell_or_uncommanded_cell(self):
        # The global sums are unchanged when only the receiver labels are swapped.
        for channel in ("pulse", "drive"):
            rows = [dict(row, target_id={"a": "b", "b": "a"}.get(row["target_id"], row["target_id"]))
                    if row["source_id"] == channel else row for row in self.rows]
            with self.subTest(channel=channel), self.assertRaises(ValueError):
                self.check(rows=rows)
        for idx in (4, 5):
            with self.subTest(idx=idx), self.assertRaises(ValueError):
                self.check(rows=self.altered_row(idx, value=1e-28))
        self.commands[1]["enabled"] = True
        with self.assertRaises(ValueError):
            self.check()

    def test_gaps_overlaps_and_out_of_order_records(self):
        for index, change in ((0, dict(start=-1)), (0, dict(stop=0)), (2, dict(start=3.0000000000005)),
                              (2, dict(start=4)), (2, dict(start=2)), (3, dict(stop=9)), (3, dict(stop=11))):
            with self.subTest(index=index, change=change), self.assertRaises(ValueError):
                self.check(rows=self.altered_row(index, **change))
        for rows in (self.rows[:1] + self.rows[2:], self.rows[::-1], self.rows + self.rows[:4],
                     self.rows + self.rows[-1:], self.rows[:6], self.rows[6:], []):
            with self.subTest(n=len(rows)), self.assertRaises(ValueError):
                self.check(rows=rows)
        for begin in (5, 7):
            with self.subTest(begin=begin), self.assertRaises(ValueError):
                self.check(rows=[*self.rows[:6], dict(self.rows[6], stop=6, value=0),
                                 dict(self.rows[6], start=begin), *self.rows[7:]])

    def test_invalid_units_nonfinite_and_out_of_range_values(self):
        for idx, change in (
            (1, dict(unit="mV")), (2, dict(unit="pA")), (3, dict(time_unit="Hz")),
            (7, dict(unit="nS")), (7, dict(unit="nA")), (7, dict(time_unit="ms")),
            (1, dict(value="NaN")), (2, dict(stop="inf")), (0, dict(value="1e-999")),
            (4, dict(value="1e308", unit="A")), (5, dict(unit="")),
        ):
            with self.subTest(idx=idx, change=change), self.assertRaises(ValueError):
                self.check(rows=self.altered_row(idx, **change))
        del self.units["/commands/1/delay"]
        with self.assertRaises(ValueError):
            self.check()

    def test_unknown_fields_unsupported_commands_and_ambiguous_overlap(self):
        for change in (dict(kind="sine"), dict(value=0), dict(enabled=1), dict(enabled="false"),
                       dict(delay=-1), dict(duration=0), dict(duration=9), dict(at=-1),
                       dict(source_id=""), dict(source_id="drive"), dict(target_id="x"),
                       dict(threshold=20), dict(passed=True)):
            old = self.commands[0]
            self.commands[0] = dict(old, **change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check()
            self.commands[0] = old
        self.commands[1]["target_id"] = "a"
        with self.assertRaisesRegex(ValueError, "重叠"):
            self.check()
        self.commands.clear()
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_run_source_or_target_and_ambiguous_rows(self):
        for change in (dict(run_id="r2"), dict(source_id="x"), dict(target_id="x"),
                       dict(source_id="pulse"), dict(kind="step")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(rows=self.altered_row(7, **change))
        for added in ("run_id", "passed"):
            with self.subTest(added=added), self.assertRaises(ValueError):
                self.check(fields=[*self.rows[0], added])
        self.spec["rtol"] = 1
        with self.assertRaises(ValueError):
            self.check()

    def test_sparse_long_window_and_short_pulse(self):
        # Measurements use only actual segments, with no expansion onto a time grid.
        self.config.update(stop=1e9)
        self.commands[0].update(at=50000, delay=0, duration=0.1)
        for row in self.rows:
            if row["stop"] == 10:
                row["stop"] = self.config["stop"]
        self.rows[:4] = [dict(self.rows[0], stop=50000), dict(self.rows[1], start=50000, stop=50000.1),
                         dict(self.rows[3], start=50000.1)]
        self.assertAlmostEqual(self.check()["sources"]["pulse"]["charge_fC"], -8)


if __name__ == "__main__":
    unittest.main()
