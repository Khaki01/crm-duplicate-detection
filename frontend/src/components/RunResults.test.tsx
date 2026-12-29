import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import type { Outcome, RunDetail, RunItem } from "../api/types";
import { RunResults } from "./RunResults";

function item(position: number, outcome: Outcome, reason: string): RunItem {
  return {
    id: position + 100,
    position,
    scenario: `Scenario ${position + 1}`,
    scenario_index: position,
    is_prerequisite: false,
    request_id: `req-${position + 1}`,
    status: "DONE",
    outcome,
    reason,
    deal_id: 1016 + position,
    primary_deal_id: outcome === "MERGED" ? 1001 : 1016 + position,
    affected_deal_ids: outcome === "MERGED" ? [1001, 1016 + position] : [1016 + position],
    started_at: "2026-03-10T12:00:00Z",
    duration_ms: 12,
  };
}

const run: RunDetail = {
  id: 7,
  workspace_id: 3,
  mode: "ALL",
  label: "All scenarios",
  status: "RUNNING",
  created_at: "2026-03-10T12:00:00Z",
  started_at: "2026-03-10T12:00:00Z",
  finished_at: null,
  duration_ms: null,
  summary: {
    total: 18, processed: 4, created: 1, merged: 2, needs_review: 1,
    duplicate_deliveries: 0, errors: 0,
  }, // prettier-ignore
  items: [
    item(0, "CREATED", "No matching deals"),
    item(1, "MERGED", "Merged into deal 1001"),
    item(2, "MERGED", "Merged into deal 1002"),
    item(3, "NEEDS_REVIEW", "Possible duplicate of deal 1013"),
  ],
};

function renderResults() {
  render(
    <MemoryRouter>
      <RunResults run={run} />
    </MemoryRouter>,
  );
}

test("shows progress and the summary", () => {
  renderResults();
  expect(screen.getByText("4 of 18 processed")).toBeInTheDocument();
  expect(screen.getByText("Running…", { exact: false })).toBeInTheDocument();
  const merged = screen.getByText("Auto-merged").closest(".tile");
  expect(merged).toHaveTextContent("2");
});

test("filters the table by outcome", async () => {
  renderResults();
  const table = screen.getByRole("table");
  expect(within(table).getAllByRole("row")).toHaveLength(5);

  await userEvent.click(screen.getByRole("button", { name: /Needs review/ }));
  const rows = within(table).getAllByRole("row");
  expect(rows).toHaveLength(2);
  expect(rows[1]).toHaveTextContent("Possible duplicate of deal 1013");

  await userEvent.click(screen.getByRole("button", { name: /All/ }));
  expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(5);
});

test("disables filters with no matching rows", () => {
  renderResults();
  expect(screen.getByRole("button", { name: /Error/ })).toBeDisabled();
});
