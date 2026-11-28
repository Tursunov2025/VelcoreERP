export default function MesDrawingLink({ url }) {
  if (!url) return null;
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="inline-flex min-h-[44px] items-center rounded-xl border px-4 text-sm font-semibold"
    >
      Chizmani ochish
    </a>
  );
}
