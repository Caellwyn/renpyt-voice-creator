import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './index.css'
import App from './App.tsx'

const queryClient = new QueryClient()

// One sound at a time, everywhere: starting any clip pauses whichever was playing.
document.addEventListener('play', (e) => {
  for (const media of document.querySelectorAll('audio')) if (media !== e.target) media.pause()
}, true)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
)
