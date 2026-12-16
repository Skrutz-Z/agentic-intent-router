import { lazy, Suspense } from "react";
import { Toaster } from "sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import ChatApp from "./ChatApp";

const ReviewPage = lazy(() => import("./review/ReviewPage"));

export default function App() {
  const isReview = window.location.pathname.replace(/\/+$/, "") === "/review";
  return (
    <TooltipProvider delayDuration={300}>
      {isReview ? (
        <Suspense fallback={null}>
          <ReviewPage />
        </Suspense>
      ) : (
        <ChatApp />
      )}
      <Toaster position="top-center" richColors closeButton toastOptions={{ className: "font-sans" }} />
    </TooltipProvider>
  );
}
