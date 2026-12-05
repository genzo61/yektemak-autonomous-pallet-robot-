// Temel bilesenler (NativeWind sinif adlariyla). Dokunma hedefleri en az 44 pt.
import type { ReactNode } from "react";
import { ActivityIndicator, Pressable, Text, TextInput, View, type TextInputProps } from "react-native";
import type { Tone } from "@/lib/format";

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <View className={cx("rounded-xl border border-border bg-surface p-4", className)}>{children}</View>;
}

type ButtonProps = {
  title: string;
  onPress: () => void;
  variant?: "primary" | "danger" | "ghost";
  disabled?: boolean;
  busy?: boolean;
  testID?: string;
};

export function Button({ title, onPress, variant = "primary", disabled, busy, testID }: ButtonProps) {
  const bg = variant === "primary" ? "bg-primary" : variant === "danger" ? "bg-err" : "bg-surface-2";
  return (
    <Pressable
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={title}
      accessibilityState={{ disabled: !!(disabled || busy), busy: !!busy }}
      disabled={disabled || busy}
      onPress={onPress}
      className={cx("min-h-[44px] items-center justify-center rounded-lg px-4", bg, (disabled || busy) && "opacity-50")}
    >
      {busy ? <ActivityIndicator color="#fff" /> : <Text className="font-semibold text-white">{title}</Text>}
    </Pressable>
  );
}

export function Field({ label, error, ...input }: TextInputProps & { label: string; error?: string | null }) {
  return (
    <View className="gap-1">
      <Text className="text-sm text-muted">{label}</Text>
      <TextInput
        accessibilityLabel={label}
        placeholderTextColor="#6b7a96"
        className={cx("min-h-[44px] rounded-lg border bg-surface-2 px-3 text-fg", error ? "border-err" : "border-border")}
        {...input}
      />
      {error ? (
        <Text accessibilityRole="alert" className="text-sm text-err">
          {error}
        </Text>
      ) : null}
    </View>
  );
}

const TONES: Record<Tone, string> = {
  ok: "bg-ok/20 text-ok",
  warn: "bg-warn/20 text-warn",
  err: "bg-err/20 text-err",
  info: "bg-primary/20 text-primary",
  muted: "bg-surface-2 text-muted",
};

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  const [bg, fg] = TONES[tone].split(" ");
  return (
    <View className={cx("self-start rounded-full px-2 py-0.5", bg)}>
      <Text className={cx("text-xs font-semibold", fg)}>{children}</Text>
    </View>
  );
}

export function ErrorText({ children }: { children: ReactNode }) {
  return (
    <Text accessibilityRole="alert" className="text-err">
      {children}
    </Text>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <Text className="py-8 text-center text-muted">{children}</Text>;
}

/** Secim listesi (istasyon/robot): yatay kaydirmasiz, sarmali cipler. */
export function ChipSelect<T extends string>({
  label,
  options,
  value,
  onChange,
  testIDPrefix,
}: {
  label: string;
  options: { value: T; label: string; disabled?: boolean }[];
  value: T | null;
  onChange: (v: T) => void;
  testIDPrefix?: string;
}) {
  return (
    <View className="gap-1" accessibilityRole="radiogroup" accessibilityLabel={label}>
      <Text className="text-sm text-muted">{label}</Text>
      <View className="flex-row flex-wrap gap-2">
        {options.map((o) => {
          const on = o.value === value;
          return (
            <Pressable
              key={o.value}
              testID={testIDPrefix ? `${testIDPrefix}-${o.value}` : undefined}
              accessibilityRole="radio"
              accessibilityLabel={o.label}
              accessibilityState={{ selected: on, disabled: !!o.disabled }}
              disabled={o.disabled}
              onPress={() => onChange(o.value)}
              className={cx(
                "min-h-[44px] justify-center rounded-lg border px-3",
                on ? "border-primary bg-primary/20" : "border-border bg-surface-2",
                o.disabled && "opacity-40",
              )}
            >
              <Text className={on ? "text-primary" : "text-fg"}>{o.label}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}
