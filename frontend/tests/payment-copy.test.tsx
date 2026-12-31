import { render } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import HelpPage from "../app/store/help/page";
import PrivacyPage from "../app/store/privacy/page";
import ReturnsPage from "../app/store/returns/page";
import TermsPage from "../app/store/terms/page";
import { Footer } from "../app/store/components/Footer";
import { BrandValues } from "../app/store/components/LuxurySections";

vi.mock("../app/store/components/Header", () => ({ Header: () => null }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/store" }));
vi.mock("next/image", () => ({ default: () => null }));

it.each([
  ["help", HelpPage], ["privacy", PrivacyPage], ["returns", ReturnsPage], ["terms", TermsPage],
  ["footer", Footer], ["shop promises", BrandValues],
])("%s: names the ways to pay that the shop has now", (_, Page) => {
  const { container } = render(<Page />);
  expect(container).toHaveTextContent(/card\b/i);
  expect(container).not.toHaveTextContent(/vietqr|bank transfer|QR code/i);
});
