import { onMounted, onUnmounted, type ShallowRef } from 'vue'

type TargetedEvent = Pick<Event, 'target' | 'currentTarget'>

export function lockScroll(root: { style: { overflow: string } }): () => void {
    const previous = root.style.overflow
    root.style.overflow = 'hidden'
    return () => {
        root.style.overflow = previous
    }
}

export function backdropDismissal(dismiss: () => void) {
    let pressedOnBackdrop = false
    return {
        pointerdown(event: TargetedEvent) {
            pressedOnBackdrop = event.target === event.currentTarget
        },
        click(event: TargetedEvent) {
            const releasedOnBackdrop = pressedOnBackdrop && event.target === event.currentTarget
            pressedOnBackdrop = false
            if (releasedOnBackdrop) dismiss()
        },
    }
}

export function useModalDialog(dialog: Readonly<ShallowRef<HTMLDialogElement | null>>, dismiss: () => void) {
    let unlockScroll = () => {}
    onMounted(() => {
        unlockScroll = lockScroll(document.documentElement)
        dialog.value?.showModal()
    })
    onUnmounted(() => unlockScroll())
    return backdropDismissal(dismiss)
}
