import { Toaster as Sonner } from 'sonner'

type ToasterProps = React.ComponentProps<typeof Sonner>

const Toaster = ({ ...props }: ToasterProps) => {
  return (
    <Sonner
      className="toaster group"
      toastOptions={{
        classNames: {
          // M3 snackbar: inverse surface, light ink, inverse-primary action (styles/m3.css .m3-toast)
          toast: 'group toast m3-toast',
        },
      }}
      {...props}
    />
  )
}

export { Toaster }
