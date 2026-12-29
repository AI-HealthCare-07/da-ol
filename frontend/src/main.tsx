import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router/dom";
import { AuthProvider } from "@/app/providers/AuthProvider";
import { router } from "@/app/router";
import { registerServiceWorker } from "@/shared/lib/serviceWorker";
import { applySavedTextSize } from "@/shared/lib/textSize";
import "@/app/styles/index.css";

applySavedTextSize(); // 글자 크게 보기를 첫 화면부터 (REQ-NFR-009)

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <RouterProvider router={router} />
    </AuthProvider>
  </StrictMode>,
);

registerServiceWorker();
