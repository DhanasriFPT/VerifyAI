import { Search } from 'lucide-react';
import { useState } from 'react';

/** Search field that applies on submit (Enter or the button), like the Reports page. */
export function SearchBox({ id, label, placeholder, onSearch }: { id: string; label: string; placeholder: string; onSearch: (q: string) => void }) {
  const [value, setValue] = useState('');
  return (
    <form
      role="search"
      className="flex gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSearch(value.trim());
      }}
    >
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <input
        id={id}
        type="search"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder={placeholder}
        className="focus-ring h-10 w-64 max-w-full rounded-md border border-border-input bg-card px-3 text-body"
      />
      <button type="submit" className="focus-ring inline-flex h-10 items-center gap-2 rounded-md border border-border-input px-3 text-button hover:bg-canvas">
        <Search aria-hidden="true" width={16} height={16} />
        Search
      </button>
    </form>
  );
}
