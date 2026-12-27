#include "shapes.h"
 
namespace geo {
 
/// File-local helper: only visible in this TU.
static double square(double x) { return x * x; }
 
Circle::Circle(double r) : radius_(r) {}
double Circle::area() const { return 3.14159265358979 * square(radius_); }
std::string Circle::name() const { return "circle"; }
 
Rect::Rect(double w, double h) : w_(w), h_(h) {}
double Rect::area() const { return w_ * h_; }
std::string Rect::name() const { return "rect"; }
 
double totalArea(const std::vector<const Shape *> &shapes) {
  double sum = 0;
  for (const Shape *s : shapes)
    sum += s->area();
  return sum;
}
 
} // namespace geo