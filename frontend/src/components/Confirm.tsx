import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";
import { useI18n } from "../i18n";
import { useBackdropClose } from "./useBackdropClose";

export interface ConfirmOptions {
  message: string;
  /** Label of the confirming button (default: "Confirm"). */
  confirmLabel?: string;
  /** Style the confirming button as destructive. */
  danger?: boolean;
}

type Confirm = (options: ConfirmOptions) => Promise<boolean>;

const Ctx = createContext<Confirm | null>(null);

/**
 * Replacement for `window.confirm`: `await confirm({ message })` resolves to true/false.
 * Shown as a modal `<dialog>` so it matches the app instead of the OS look.
 */
export function ConfirmProvider({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const [pending, setPending] = useState<ConfirmOptions | null>(null);
  const resolver = useRef<((ok: boolean) => void) | null>(null);

  const confirm = useCallback<Confirm>((options) => {
    resolver.current?.(false); // a newer question replaces an unanswered one
    setPending(options);
    return new Promise<boolean>((resolve) => {
      resolver.current = resolve;
    });
  }, []);

  function answer(ok: boolean) {
    resolver.current?.(ok);
    resolver.current = null;
    setPending(null);
  }

  return (
    <Ctx.Provider value={confirm}>
      {children}
      {pending && (
        <ConfirmDialog
          options={pending}
          confirmLabel={pending.confirmLabel ?? t("common.confirm")}
          cancelLabel={t("common.cancel")}
          onAnswer={answer}
        />
      )}
    </Ctx.Provider>
  );
}

function ConfirmDialog({
  options,
  confirmLabel,
  cancelLabel,
  onAnswer,
}: {
  options: ConfirmOptions;
  confirmLabel: string;
  cancelLabel: string;
  onAnswer: (ok: boolean) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const backdrop = useBackdropClose(dialog, () => onAnswer(false));
  return (
    <dialog
      className="modal confirm"
      aria-label={options.message}
      ref={(el) => {
        dialog.current = el;
        if (el && !el.open) el.showModal();
      }}
      onCancel={(e) => {
        e.preventDefault(); // Escape: we unmount it ourselves
        onAnswer(false);
      }}
      {...backdrop}
    >
      <p>{options.message}</p>
      <div className="row confirm-actions">
        <button className="secondary" autoFocus onClick={() => onAnswer(false)}>
          {cancelLabel}
        </button>
        <button className={options.danger ? "danger" : undefined} onClick={() => onAnswer(true)}>
          {confirmLabel}
        </button>
      </div>
    </dialog>
  );
}

export function useConfirm(): Confirm {
  const confirm = useContext(Ctx);
  if (!confirm) throw new Error("useConfirm needs a ConfirmProvider");
  return confirm;
}
