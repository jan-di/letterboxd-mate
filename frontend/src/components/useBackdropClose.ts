import { useRef, type PointerEvent, type RefObject } from "react";

/**
 * Props for a modal `<dialog>` that closes when the backdrop is clicked.
 *
 * A click only counts if the press *and* the release happened on the backdrop. Otherwise
 * selecting text in an input and letting go outside the dialog would close it, because the
 * browser then reports the click on the dialog element itself.
 */
export function useBackdropClose(dialog: RefObject<HTMLDialogElement | null>, close: () => void) {
  const pressedOnBackdrop = useRef(false);
  return {
    onPointerDown: (e: PointerEvent) => {
      pressedOnBackdrop.current = e.target === dialog.current;
    },
    onClick: (e: { target: EventTarget }) => {
      if (pressedOnBackdrop.current && e.target === dialog.current) close();
      pressedOnBackdrop.current = false;
    },
  };
}
