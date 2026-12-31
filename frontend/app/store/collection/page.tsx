import type { Metadata } from "next";
import { describeListing } from "@/lib/catalog-presentation";
import Storefront from "../components/Storefront";

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

/**
 * Reading the query here also makes Next build this page for each request, and the filters depend on that.
 * Next 16.2 can file a prebuilt page under its bare address together with the first query it was opened with,
 * and then sends every later filter, sort and search back to that first query.
 */
export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const query = Object.entries(await searchParams).map(([key, value]) => [key, [value].flat()[0] ?? ""]);
  return { title: `${describeListing(new URLSearchParams(query)).name} | TrueLook` };
}

export default function CollectionPage() { return <Storefront listing />; }
