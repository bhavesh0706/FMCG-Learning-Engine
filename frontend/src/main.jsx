import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import { startNavHistory } from './services/navHistory'
// Phone layer (bottom tab bar, safe areas, touch targets): must load after App.css
import './responsive.css'
import { installTableLabels } from './services/tableLabels'
import { installTrimOnBlur } from './services/text'
import { installEnterToSubmit } from './services/enterSubmit'
import { installCaretAtEnd, installTabOrder } from './services/tabOrder'

// The app's own history (Back button), before the first page is shown.
startNavHistory()
// Tab reaches every button and link of the page (Safari skips them by default)
installTabOrder()
// Tab into a filled field: the caret goes after the last letter
installCaretAtEnd()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// Phone cards for list tables: label each value with its column name.
installTableLabels()

// Leading / trailing spaces are removed from every text field when it's left.
installTrimOnBlur()

// Enter / Return submits the form being filled in (its primary button); no double submissions.
installEnterToSubmit()
