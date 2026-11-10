import { create } from "zustand";
import { fetchMe, login as apiLogin, tokenStore, UNAUTHORIZED_EVENT, type Me } from "../lib/api";

interface AuthState {
  user: Me | null;
  loading: boolean;
  init: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

export const useAuth = create<AuthState>((set) => {
  // A dead session anywhere (refresh failed, account deactivated) sends the user back to the login page.
  if (typeof window !== "undefined") window.addEventListener(UNAUTHORIZED_EVENT, () => set({ user: null }));
  return {
    user: null,
    loading: true,
    async init() {
      if (!tokenStore.get()) return set({ user: null, loading: false });
      const user = await fetchMe();
      if (!user) tokenStore.clear();
      set({ user, loading: false });
    },
    async login(email, password) {
      await apiLogin(email, password);
      set({ user: await fetchMe() });
    },
    logout() {
      tokenStore.clear();
      set({ user: null });
    },
  };
});
