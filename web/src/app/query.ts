import { QueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/fetcher";

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // 4xx tekrar denenmez (yetki/dogrulama); ag/5xx bir kez
        retry: (count, err) => !(err instanceof ApiError && err.status >= 400 && err.status < 500) && count < 1,
        refetchOnWindowFocus: false,
      },
      mutations: { retry: false },
    },
  });
}
