import { createClient } from "@supabase/supabase-js";

export const supabaseProjectUrl = import.meta.env.VITE_SUPABASE_URL?.trim() ?? "";
export const supabasePublicKey = import.meta.env.VITE_SUPABASE_ANON_KEY?.trim() ?? "";

export const isSupabaseConfigured = Boolean(supabaseProjectUrl && supabasePublicKey);

export const supabase =
  supabaseProjectUrl && supabasePublicKey
    ? createClient(supabaseProjectUrl, supabasePublicKey, {
        auth: {
          autoRefreshToken: true,
          persistSession: true,
          detectSessionInUrl: true,
        },
      })
    : null;
