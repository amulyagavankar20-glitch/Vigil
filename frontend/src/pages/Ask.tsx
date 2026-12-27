import Chat from "../components/Chat";
import SchemaBrowser from "../components/SchemaBrowser";

export default function Ask() {
  return (
    <div className="grid gap-5 py-6 lg:grid-cols-[260px_minmax(0,1fr)] lg:gap-8">
      <SchemaBrowser />
      <main className="min-w-0">
        <Chat />
      </main>
    </div>
  );
}
