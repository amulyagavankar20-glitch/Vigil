import Chat from "../components/Chat";
import SchemaBrowser from "../components/SchemaBrowser";

export default function Ask() {
  return (
    <div className="grid gap-6 py-6 md:grid-cols-[240px_1fr]">
      <SchemaBrowser />
      <main>
        <Chat />
      </main>
    </div>
  );
}
