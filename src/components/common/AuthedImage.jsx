import useAuthedImage from "../../hooks/useAuthedImage.js";

export default function AuthedImage({ path, alt, ...props }) {
  const { src, error } = useAuthedImage(path);
  if (error) return <div className="img-missing">Image unavailable</div>;
  if (!src) return <div className="img-loading" aria-label="Loading image" />;
  return <img src={src} alt={alt} {...props} />;
}
