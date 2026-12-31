import Link from "next/link";
import { ContentPage, ContentSection } from "../content-page";

export const metadata = { title: "Returns & cancellations | TrueLook" };

export default function Page() {
  return (
    <ContentPage eyebrow="Returns & cancellations" title="Returns & cancellations." description="Check your order status before making changes. Available actions appear in your order history.">
      <ContentSection number="01" title="When can I cancel an order?"><p>You can cancel a card order awaiting payment or a confirmed COD order before shipping. Open <Link href="/store/orders">My orders</Link> and choose “Cancel Order” when the button is available.</p></ContentSection>
      <ContentSection number="02" title="After cancellation"><p>Confirm your cancellation request and wait for the page to update. If it fails, check the error message and reload the order status.</p></ContentSection>
      <ContentSection number="03" title="Returns"><p>There is no connected returns process, and no return address is published. If the store cancels an order that you paid by card, the full amount is refunded to that card.</p><p>Speak with the store operator if you need to simulate a return.</p></ContentSection>
    </ContentPage>
  );
}
