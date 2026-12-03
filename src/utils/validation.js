/** Client-side checks; the server validates everything again. */
export function validatePatient(v) {
  const errors = {};
  if (!v.full_name.trim()) errors.full_name = "Name is required.";
  if (v.date_of_birth && new Date(v.date_of_birth) > new Date()) errors.date_of_birth = "Date of birth cannot be in the future.";
  if (v.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.email)) errors.email = "Enter a valid email address.";
  if (v.phone && !/^[+\d][\d\s-]{6,19}$/.test(v.phone)) errors.phone = "Enter a valid phone number.";
  return errors;
}
