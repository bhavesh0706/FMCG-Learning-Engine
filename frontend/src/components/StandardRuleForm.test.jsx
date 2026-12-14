import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const cleanupAndRender = (ui) => { cleanup(); return render(ui); };

vi.mock("../services/nextApi", async (importOriginal) => ({
  ...(await importOriginal()),
  listStandards: vi.fn(),
  addStandard: vi.fn(async (body) => ({ id: 99, ...body })),
  changeStandard: vi.fn(async (id, body) => ({ id, ...body })),
  removeStandard: vi.fn(async () => ({})),
}));

// Master > Recipe standard type, as the server sends it ("Every ingredient has a Cost per KG" was deleted there).
vi.mock("../services/lov", async (importOriginal) => ({
  ...(await importOriginal()),
  lovReady: () => true,
  masterOptions: (code) => (code === "RECIPE_STANDARD_TYPE" ? [
    { code: "required_ingredient", label: "Must contain an ingredient" },
    { code: "ingredient_share", label: "Ingredient usage % between" },
    { code: "ingredient_cost_per_kg", label: "Ingredient cost at most (per UOM)" },
    { code: "max_cost_per_kg", label: "Recipe cost at most (per UOM, whole recipe)" },
    { code: "custom", label: "Custom rule (by quantity)" },
  ] : []),
}));

import { addStandard, changeStandard, listStandards } from "../services/nextApi";
import { StandardsCard } from "./RecipeExtras";
import StandardRuleForm, { ingredientsTaken, initialRuleForm, switchRuleKind } from "./StandardRuleForm";

// jsdom has no scrolling: the dropdown list scrolls its active option into view.
Element.prototype.scrollIntoView = function scrollIntoView() {};

const SUGAR = { id: 1, name: "Sugar usage %", kind: "ingredient_share", ingredient: "Sugar", min_value: 7, max_value: 10, unit: null, product_id: 5 };
const CARDAMOM = { id: 2, name: "Cardamom cost limit", kind: "ingredient_cost_per_kg", ingredient: "Cardamom", min_value: null, max_value: 2500, unit: "kg", product_id: 5 };

describe("rule form values (pure)", () => {
  it("a new rule starts from the defaults of its type, never from another rule", () => {
    expect(initialRuleForm(null)).toEqual({ name: "", kind: "ingredient_share", ingredient: "", min_value: "", max_value: "", unit: "kg", scope: "" });
    expect(initialRuleForm(null, "max_cost_per_kg").kind).toBe("max_cost_per_kg");
  });

  it("editing a saved rule loads exactly that rule's values", () => {
    expect(initialRuleForm(SUGAR)).toMatchObject({ name: "Sugar usage %", kind: "ingredient_share", ingredient: "Sugar", min_value: "8.5", max_value: "8.5", unit: "kg" }); // a 7–10% range opens at its middle
    expect(initialRuleForm(CARDAMOM)).toMatchObject({ kind: "ingredient_cost_per_kg", ingredient: "Cardamom", min_value: "", max_value: "2500" });
  });

  it("switching type clears values that mean something else in the new type", () => {
    const share = { ...initialRuleForm(null), ingredient: "Sugar", name: "Sugar usage %", min_value: "7", max_value: "10", unit: "g" };
    // % limits never become price limits; the suggested name follows the type; the ingredient fits both
    expect(switchRuleKind(share, "ingredient_cost_per_kg")).toMatchObject({
      kind: "ingredient_cost_per_kg", ingredient: "Sugar", name: "Sugar cost limit", min_value: "", max_value: "", unit: "kg" });
    // a type without an ingredient drops it (and its suggested name)
    expect(switchRuleKind(share, "max_cost_per_kg")).toMatchObject({ kind: "max_cost_per_kg", ingredient: "", name: "", min_value: "", max_value: "" });
    expect(switchRuleKind(share, "costs_complete")).toMatchObject({ ingredient: "", min_value: "", max_value: "" });
  });

  it("a name the person typed is kept when the type changes; the same type changes nothing", () => {
    const typed = { ...initialRuleForm(null), ingredient: "Sugar", name: "Sugar between 7 and 10", min_value: "7" };
    expect(switchRuleKind(typed, "required_ingredient").name).toBe("Sugar between 7 and 10");
    expect(switchRuleKind(typed, "ingredient_share")).toBe(typed);
  });
});

describe("Recipe standards: adding and editing rules", () => {
  beforeEach(() => {
    listStandards.mockResolvedValue({ standards: [SUGAR, CARDAMOM] });
    addStandard.mockClear();
    changeStandard.mockClear();
    window.confirm = vi.fn(() => true); // confirmDialog falls back to window.confirm without a ConfirmHost
  });

  // The product has approved ingredients: rules can be added (without them, Add is blocked: see below).
  const renderCard = async (approved = ["Sugar", "Cardamom", "Milk"]) => {
    render(<StandardsCard standards={{ passed: true, failed_count: 0, results: [] }} productId={5} readOnly={false} approved={approved} />);
    await screen.findByText("Sugar usage %");
  };

  it("a rule can't be added before the product has ingredients", async () => {
    await renderCard([]);
    expect(screen.getByRole("button", { name: "+ Add a rule for this product" }).disabled).toBe(true);
    expect(screen.getByText("Add ingredients in Approved Ingredients first.")).toBeTruthy();
  });

  it("the Custom rule type isn't offered", async () => {
    await renderCard();
    fireEvent.click(screen.getByRole("button", { name: "+ Add a rule for this product" }));
    fireEvent.click(screen.getByRole("button", { name: "Rule type" }));
    expect(await screen.findByRole("option", { name: /Ingredient usage %/i })).toBeTruthy();
    expect(screen.queryByRole("option", { name: /Custom rule/ })).toBeNull();
  });
  const editButtonOf = (name) => within(screen.getByText(name).closest("li")).getByRole("button", { name: "Edit" });
  const field = (label) => screen.getByLabelText(label);

  it("Edit loads the saved rule's own values", async () => {
    await renderCard();
    fireEvent.click(editButtonOf("Sugar usage %"));
    expect(field("Rule name").value).toBe("Sugar usage %");
    expect(screen.queryByLabelText("Min %")).toBeNull(); // one Usage % box
    expect(field("Usage %").value).toBe("8.5");
  });

  it("Add after unsaved edits of another rule: the new form is clean and nothing is carried over or saved", async () => {
    await renderCard();
    fireEvent.click(editButtonOf("Sugar usage %"));
    fireEvent.change(field("Rule name"), { target: { value: "Sugar 8 to 12 (unsaved)" } });
    fireEvent.change(field("Usage %"), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "+ Add a rule for this product" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Add product rule" })).toBeTruthy());
    expect(window.confirm).toHaveBeenCalledTimes(1); // asked before dropping the unsaved changes
    expect(screen.getAllByLabelText("Rule name")).toHaveLength(1); // one editor at a time
    expect(field("Rule name").value).toBe("");
    expect(field("Usage %").value).toBe("");
    expect(screen.getByRole("button", { name: "Ingredient" }).textContent).not.toContain("Sugar");
    expect(changeStandard).not.toHaveBeenCalled(); // the saved rule is untouched
    expect(addStandard).not.toHaveBeenCalled();
  });

  it("keeping the unsaved changes (Cancel) leaves the edited rule open as it was", async () => {
    window.confirm = vi.fn(() => false);
    await renderCard();
    fireEvent.click(editButtonOf("Sugar usage %"));
    fireEvent.change(field("Usage %"), { target: { value: "8" } });
    fireEvent.click(screen.getByRole("button", { name: "+ Add a rule for this product" }));
    await waitFor(() => expect(window.confirm).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Add product rule" })).toBeNull();
    expect(field("Usage %").value).toBe("8");
  });

  it("every Add starts fresh, also after typing in a new rule and cancelling it", async () => {
    await renderCard();
    fireEvent.click(screen.getByRole("button", { name: "+ Add a rule for this product" }));
    fireEvent.change(field("Rule name"), { target: { value: "Half-typed rule" } });
    fireEvent.change(field("Usage %"), { target: { value: "55" } });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "+ Add a rule for this product" }));
    expect(field("Rule name").value).toBe("");
    expect(field("Usage %").value).toBe("");
  });

  it("switching to another existing rule loads that rule (not the previous one's values)", async () => {
    await renderCard();
    fireEvent.click(editButtonOf("Sugar usage %"));
    fireEvent.change(field("Usage %"), { target: { value: "15" } });
    fireEvent.click(editButtonOf("Cardamom cost limit"));
    await waitFor(() => expect(field("Rule name").value).toBe("Cardamom cost limit"));
    expect(screen.queryByLabelText("Usage %")).toBeNull();
    expect(field("Max GH₵ per kg").value).toBe("2500");
  });

  it("changing the rule type in the form clears the old type's limits", async () => {
    await renderCard();
    fireEvent.click(screen.getByRole("button", { name: "+ Add a rule for this product" }));
    fireEvent.change(field("Usage %"), { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "Rule type" }));
    fireEvent.click(await screen.findByRole("option", { name: /Recipe cost at most/ }));
    expect(screen.queryByLabelText("Usage %")).toBeNull();
    expect(field("Max GH₵ per kg").value).toBe(""); // not the 10 typed as a percentage
  });

  it("offers only the rule types in Master, never ones written in the code", async () => {
    await renderCard();
    fireEvent.click(screen.getByRole("button", { name: "+ Add a rule for this product" }));
    fireEvent.click(screen.getByRole("button", { name: "Rule type" }));
    const names = (await screen.findAllByRole("option")).map((o) => o.textContent);
    expect(names).toEqual(expect.arrayContaining(["Must contain an ingredient", "Ingredient usage % between"]));
    expect(names.join(" ")).not.toMatch(/Every ingredient has a Cost per KG/i);
  });

  it("a new rule is saved as a new rule (POST), an edited one as that rule (PUT)", async () => {
    await renderCard();
    fireEvent.click(screen.getByRole("button", { name: "+ Add a rule for this product" }));
    fireEvent.change(field("Rule name"), { target: { value: "Salt usage %" } });
    fireEvent.change(field("Usage %"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Add product rule" }));
    await waitFor(() => expect(addStandard).toHaveBeenCalledTimes(1));
    expect(addStandard.mock.calls[0][0]).toMatchObject({ name: "Salt usage %", kind: "ingredient_share", max_value: 2, min_value: 2, product_id: 5 }); // one exact share
    expect(changeStandard).not.toHaveBeenCalled();
    fireEvent.click(editButtonOf("Sugar usage %"));
    fireEvent.change(field("Usage %"), { target: { value: "11" } });
    fireEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await waitFor(() => expect(changeStandard).toHaveBeenCalledWith(1, expect.objectContaining({ max_value: 11, min_value: 11 })));
  });
});

describe("an ingredient isn't offered again for the same rule type", () => {
  const RULES = [
    { id: 11, name: "Contains sugar", kind: "required_ingredient", ingredient: "sugar" },
    { id: 12, name: "Contains pinepale", kind: "required_ingredient", ingredient: "Pinepale" },
    { id: 13, name: "sugar usage %", kind: "ingredient_share", ingredient: "sugar", min_value: 25, max_value: 35 },
  ];
  const APPROVED = ["pinepale", "sugar", "wheat flour"];
  const optionsShown = async () => {
    fireEvent.click(screen.getByRole("button", { name: "Ingredient" }));
    return (await screen.findAllByRole("option")).map((o) => o.textContent.trim());
  };

  it("ingredientsTaken: only rules of the same type count, and never the rule being edited", () => {
    expect([...ingredientsTaken(RULES, "required_ingredient")].sort()).toEqual(["pinepale", "sugar"]);
    expect([...ingredientsTaken(RULES, "ingredient_share")]).toEqual(["sugar"]);
    expect([...ingredientsTaken(RULES, "ingredient_cost_per_kg")]).toEqual([]);
    expect([...ingredientsTaken(RULES, "required_ingredient", 11)]).toEqual(["pinepale"]);
    expect([...ingredientsTaken(RULES, "max_cost_per_kg")]).toEqual([]);
  });

  it("a new “Must contain” rule offers only wheat flour; another type still offers sugar", async () => {
    render(<StandardRuleForm productId={5} approved={APPROVED} rules={RULES} initialKind="required_ingredient" />);
    expect((await optionsShown()).filter((o) => APPROVED.includes(o))).toEqual(["wheat flour"]);
    fireEvent.keyDown(document.activeElement, { key: "Escape" });
    cleanupAndRender(<StandardRuleForm productId={5} approved={APPROVED} rules={RULES} initialKind="ingredient_cost_per_kg" />);
    expect((await optionsShown()).filter((o) => APPROVED.includes(o))).toEqual(APPROVED);
  });

  it("editing “Contains sugar” still offers sugar (its own ingredient)", async () => {
    render(<StandardRuleForm productId={5} approved={APPROVED} rules={RULES} rule={RULES[0]} />);
    expect((await optionsShown()).filter((o) => APPROVED.includes(o))).toEqual(["sugar", "wheat flour"]);
  });

  it("a typed ingredient that already has this rule type is refused before saving", async () => {
    addStandard.mockClear();
    render(<StandardRuleForm productId={5} approved={APPROVED} rules={RULES} initialKind="required_ingredient" />);
    fireEvent.click(screen.getByRole("button", { name: "Ingredient" }));
    const search = await screen.findByRole("searchbox");
    fireEvent.change(search, { target: { value: "Sugar" } });
    fireEvent.keyDown(search, { key: "Enter" });
    fireEvent.change(screen.getByLabelText("Rule name"), { target: { value: "Contains Sugar again" } });
    fireEvent.click(screen.getByRole("button", { name: "Add product rule" }));
    expect(screen.getByRole("alert").textContent).toMatch(/already has a/);
    expect(addStandard).not.toHaveBeenCalled();
  });
});