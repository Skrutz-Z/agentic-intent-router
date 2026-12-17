import { createContext, useContext } from "react";
import { DEFAULT_BRAND, type Brand } from "@/lib/brand";

export const BrandContext = createContext<Brand>(DEFAULT_BRAND);
export const useBrand = () => useContext(BrandContext);
