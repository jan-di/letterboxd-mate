import { useAuth } from "../auth";

export default function Home() {
  const { user, logout } = useAuth();
  return (
    <main className="card">
      <h1>Hello, {user?.username}</h1>
      <p className="muted">You are logged in. Settings and features will show up here.</p>
      <button onClick={() => void logout()}>Log out</button>
    </main>
  );
}
